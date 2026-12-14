"""Live remote screen for a macOS runner: streamed screen, live pointer, clicks.

Replaces the old one-screencapture-per-request version. That one re-took a full
screenshot on every 1.2 s poll (spawn + encode + transfer, ~2 s of latency) and
worked out the click coordinates in the browser, in screenshot pixels - which is
2x off on a retina runner, so taps landed in the wrong place and the user had no
cursor to aim with.

This one:
  * captures on a background thread, downscaled + JPEG, and pushes the frames as
    a single multipart MJPEG stream, so the page never reloads mid-click;
  * captures WITH the cursor (-C), so hovering is visible in the stream;
  * maps image pixels -> logical points on the server, so retina does not matter;
  * serialises input through one worker so rapid taps keep their order;
  * echoes the click locally as a ring, so there is instant feedback even while
    the round trip through the tunnel is in flight.

Network egress is untouched: this only drives the screen, the app's own traffic
still leaves through the residential proxy.
"""

import os
import queue
import shlex
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

CLICK = os.environ.get("CLICLICK", "/opt/homebrew/bin/cliclick")
RAW = "/tmp/_srv_raw.jpg"
OUT = "/tmp/_srv_out.jpg"
MAXW = 1440          # downscale target; big enough to read, small enough to stream
QUALITY = 55
BOUNDARY = "fmboundary"

_run = lambda c: subprocess.run(c, shell=True, text=True, capture_output=True)


# ---------------------------------------------------------------- coordinates
_ls = {"w": 0, "h": 0, "at": 0.0}
_ls_lock = threading.Lock()


def logical_size():
    """Desktop size in points (what cliclick counts in). Cached for 30 s."""
    with _ls_lock:
        if _ls["w"] and time.time() - _ls["at"] < 30:
            return _ls["w"], _ls["h"]
    w = h = 0
    r = _run('osascript -e \'tell application "Finder" to get bounds of window of desktop\'')
    try:
        parts = [int(float(p)) for p in r.stdout.strip().split(",")]
        if len(parts) == 4 and parts[2] > 100:
            w, h = parts[2], parts[3]
    except ValueError:
        pass
    if not w:
        # heuristic: retina screenshots are 2x the point size, non-retina 1x
        pw, ph = _frame_dims()
        s = 2 if pw >= 2400 else 1
        w, h = max(pw // s, 1), max(ph // s, 1)
    with _ls_lock:
        _ls.update(w=w, h=h, at=time.time())
    return w, h


def _frame_dims():
    with _frame_lock:
        return _frame["dw"], _frame["dh"]


def to_points(ix, iy):
    """Image pixel -> screen point, using the frame the browser actually saw."""
    sw, sh = _frame_dims()
    if not sw or not sh:
        return None
    lw, lh = logical_size()
    return round(ix * lw / sw), round(iy * lh / sh)


# -------------------------------------------------------------------- capture
_frame = {"data": None, "dw": 0, "dh": 0, "seq": 0}
_frame_lock = threading.Lock()
_frame_cv = threading.Condition(_frame_lock)


def jpeg_size(b):
    """(w, h) from a JPEG's SOF marker - no PIL on the runner."""
    i = 2
    n = len(b)
    while i < n - 9:
        if b[i] != 0xFF:
            i += 1
            continue
        m = b[i + 1]
        if m in (0xC0, 0xC1, 0xC2):
            return (b[i + 7] << 8) | b[i + 8], (b[i + 5] << 8) | b[i + 6]
        if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7:
            i += 2
        else:
            i += 2 + ((b[i + 2] << 8) | b[i + 3])
    return 0, 0


def cap_loop():
    last = b""
    while True:
        t0 = time.time()
        _run(f"screencapture -x -C -t jpg {RAW}")
        _run(f"sips -Z {MAXW} -s format jpeg -s formatOptions {QUALITY} {RAW} --out {OUT}")
        data = b""
        for p in (OUT, RAW):
            try:
                data = open(p, "rb").read()
                break
            except OSError:
                continue
        if data:
            w, h = jpeg_size(data)
            if w:
                with _frame_cv:
                    if data != last:
                        last = data
                        _frame.update(data=data, dw=w, dh=h, seq=_frame["seq"] + 1)
                        _frame_cv.notify_all()
        time.sleep(max(0.0, 0.10 - (time.time() - t0)))


# ---------------------------------------------------------------------- input
_q = queue.Queue()
_pending_move = [None]


def worker():
    while True:
        cmd = _q.get()
        try:
            if isinstance(cmd, list):   # cliclick argument list for a batched move
                _run(" ".join(cmd))
            else:
                _run(cmd)
        except Exception:
            pass
        finally:
            _q.task_done()


def move(x, y):
    p = to_points(x, y)
    if not p:
        return
    _pending_move[0] = f"{CLICK} -w 5 m:{p[0]},{p[1]}"
    if _q.qsize() < 3:
        _q.put(_pending_move[0])


def click(x, y, double=False):
    p = to_points(x, y)
    if not p:
        return
    verb = "dc" if double else "c"
    _q.put(f"{CLICK} -w 20 {verb}:{p[0]},{p[1]}")


def key(name):
    if name in ("cmd-tab", "cmd-space", "cmd-comma", "shift-tab"):
        a, b = {"cmd-tab": ("cmd", "tab"), "cmd-space": ("cmd", "space"),
                "cmd-comma": ("cmd", "comma"), "shift-tab": ("shift", "tab")}[name]
        _q.put(f"{CLICK} kd:{a} kp:{b} ku:{a}")
        return
    _q.put(f"{CLICK} kp:{name}")


def scroll(direction):
    code = "arrow-down" if direction == "down" else "arrow-up"
    _q.put(f"{CLICK} " + " ".join([f"kp:{code}"] * 3))


def type_text(t):
    _q.put(f"{CLICK} -w 40 t:{shlex.quote(t)}")


def kc(service):
    return _run(f'security find-generic-password -s "{service}" -w 2>/dev/null || true').stdout.strip()


# ----------------------------------------------------------------------- page
PAGE = """<!doctype html><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>runner</title>
<style>
 :root{--b:#2d6cdf}
 body{background:#0f1113;color:#dcdcdc;font:13px system-ui;margin:0;padding:6px}
 #wrap{position:relative;display:inline-block;max-width:100%}
 #s{display:block;max-width:100%;border:1px solid #303338;cursor:crosshair;image-rendering:auto}
 .ring{position:absolute;width:26px;height:26px;margin:-13px 0 0 -13px;border:2px solid #ff3b30;
       border-radius:50%;pointer-events:none;animation:f .45s ease-out forwards}
 @keyframes f{to{transform:scale(.35);opacity:0}}
 #bar{display:flex;gap:5px;flex-wrap:wrap;margin:0 0 6px}
 #bar2{display:flex;gap:5px;flex-wrap:wrap;margin:6px 0}
 input{flex:1;min-width:140px;padding:7px;font-size:16px;background:#1b1e22;color:#eee;border:1px solid #333;border-radius:4px}
 button{padding:7px 11px;font-size:14px;background:#23272c;color:#e6e6e6;border:1px solid #34383d;border-radius:4px}
 button.p{background:var(--b);border-color:var(--b);color:#fff}
 #st{font-family:ui-monospace,monospace;color:#6f7;font-size:12px;margin-top:4px}
</style>
<div id=bar>
 <input id=t placeholder="type into the runner…" autocomplete=off>
 <button class=p onclick=typ()>Type</button>
</div>
<div id=bar2>
 <button onclick=k('return')>Return</button>
 <button onclick=k('esc')>Esc</button>
 <button onclick=k('tab')>Tab</button>
 <button onclick=k('shift-tab')>&#8679;Tab</button>
 <button onclick=k('cmd-tab')>&#8984;Tab</button>
 <button onclick=k('cmd-space')>&#8984;Space</button>
 <button onclick=sc('up')>&#9650;</button>
 <button onclick=sc('down')>&#9660;</button>
 <button onclick=fetch('/settings')>Apple&#8202;ID</button>
 <button onclick=fetch('/chrome')>&#8635; Chrome</button>
</div>
<div id=wrap><img id=s src="/stream"></div>
<div id=st>…</div>
<script>
const img=document.getElementById('s'), wrap=document.getElementById('wrap'), st=document.getElementById('st');
let scale=1, mvT=0;
// scale from the live frame: naturalWidth of the streamed image vs its shown size
setInterval(()=>{ if(img.naturalWidth) scale=img.naturalWidth/img.clientWidth; },500);
function at(e){ const r=img.getBoundingClientRect(); return [e.clientX-r.left, e.clientY-r.top]; }
img.addEventListener('pointermove',e=>{ const n=Date.now(); if(n-mvT<50) return; mvT=n; const [x,y]=at(e); fetch('/move?x='+Math.round(x)+'&y='+Math.round(y)); });
img.addEventListener('pointerdown',e=>{
  e.preventDefault();
  const [x,y]=at(e);
  const px=Math.round(x*scale), py=Math.round(y*scale);
  const d=document.createElement('div'); d.className='ring';
  d.style.left=x+'px'; d.style.top=y+'px'; wrap.appendChild(d);
  setTimeout(()=>d.remove(),450);
  fetch('/click?x='+px+'&y='+py+(e.detail>1?'&d=1':''));
});
img.oncontextmenu=e=>e.preventDefault();
function typ(){ const i=document.getElementById('t'); if(i.value){ fetch('/type?t='+encodeURIComponent(i.value)); i.value=''; } }
function k(c){ fetch('/kp?c='+c); }
function sc(d){ fetch('/scroll?d='+d); }
document.getElementById('t').onkeydown=e=>{ if(e.key==='Enter'){ typ(); e.preventDefault(); } };
setInterval(()=>fetch('/state').then(r=>r.text()).then(t=>st.textContent=t).catch(()=>{}),3000);
</script>"""


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _q(self, name, default=""):
        return parse_qs(urlparse(self.path).query).get(name, [default])[0]

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/":
            return self._send(200, PAGE)
        if p == "/stream":
            return self.stream()
        if p == "/move":
            move(int(self._q("x", "0")), int(self._q("y", "0")))
            return self._send(200, "ok", "text/plain")
        if p == "/click":
            click(int(self._q("x", "0")), int(self._q("y", "0")), self._q("d") == "1")
            return self._send(200, "ok", "text/plain")
        if p == "/type":
            t = self._q("t")
            if t:
                type_text(t)
            return self._send(200, "ok", "text/plain")
        if p == "/kp":
            key(self._q("c"))
            return self._send(200, "ok", "text/plain")
        if p == "/scroll":
            scroll(self._q("d", "down"))
            return self._send(200, "ok", "text/plain")
        if p == "/settings":
            _run('open "x-apple.systempreferences:com.apple.AppleAccount"')
            return self._send(200, "ok", "text/plain")
        if p == "/chrome":
            u = _run('osascript -e \'tell application "Safari" to get URL of front document\'').stdout.strip()
            if u.startswith("http"):
                _run('open -a "Google Chrome" ' + shlex.quote(u))
                return self._send(200, "opened in Chrome: " + u, "text/plain")
            return self._send(200, "no safari url", "text/plain")
        if p == "/sh":
            c = self._q("c")
            if c:
                r = _run(c)
                return self._send(200, (r.stdout or "") + (r.stderr or "") or "ok", "text/plain")
            return self._send(200, "no cmd", "text/plain")
        if p == "/state":
            at = kc("com.neelmakhecha.milq.accessToken")
            rt = kc("com.neelmakhecha.milq.refreshToken")
            msg = f"access={len(at)}B refresh={len(rt)}B"
            return self._send(200, ("ENROLLED  " if at else "") + msg, "text/plain")
        if p == "/tokens":
            import json
            out = {k: kc(k) for k in ("com.neelmakhecha.milq.auth",
                                      "com.neelmakhecha.milq.accessToken",
                                      "com.neelmakhecha.milq.refreshToken")}
            return self._send(200, json.dumps(out), "application/json")
        if p == "/shot.jpg":
            with _frame_lock:
                data = _frame["data"]
            if data:
                return self._send(200, data, "image/jpeg")
            return self._send(404, b"")
        return self._send(404, "no")

    def do_POST(self):
        # /type needs a request body or query; support both, keep it simple
        if urlparse(self.path).path == "/type":
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n).decode() if n else ""
            q = self._q("t")
            raw = q or (parse_qs(body).get("t", [""])[0])
            if raw:
                type_text(raw)
            return self._send(200, "ok", "text/plain")
        return self.do_GET()

    def stream(self):
        with _frame_lock:
            seq = 0
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            while True:
                with _frame_cv:
                    _frame_cv.wait_for(lambda: _frame["seq"] != seq, timeout=2.0)
                    if _frame["seq"] == seq or not _frame["data"]:
                        continue
                    seq = _frame["seq"]
                    data = _frame["data"]
                self.wfile.write(
                    f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(data)}\r\n\r\n".encode())
                self.wfile.write(data)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return


if __name__ == "__main__":
    threading.Thread(target=cap_loop, daemon=True).start()
    for _ in range(2):
        threading.Thread(target=worker, daemon=True).start()
    port = int(os.environ.get("PORT", "8099"))
    print("listening on", port, flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
