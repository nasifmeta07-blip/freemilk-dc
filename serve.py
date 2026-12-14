"""Live remote screen for a macOS runner: screenshot + click + type over HTTP.

The runner is headless, so this serves the actual screen and lets a human click
it from a browser. Network egress still goes through the residential proxy, so
it is the runner's device identity that signs in, not the viewer's.
"""
import base64, os, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLICK = "/opt/homebrew/bin/cliclick"


def run(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def kc(service):
    return run(f'security find-generic-password -s "{service}" -w 2>/dev/null || true').stdout.strip()


PAGE = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>runner screen</title>
<style>
 body{background:#111;color:#ddd;font:14px system-ui;margin:0;padding:8px}
 #s{width:100%;max-width:1100px;display:block;border:1px solid #333;cursor:crosshair}
 #bar{display:flex;gap:6px;margin:6px 0;flex-wrap:wrap}
 input{flex:1;min-width:180px;padding:8px;font-size:16px;background:#222;color:#eee;border:1px solid #444}
 button{padding:8px 12px;font-size:15px;background:#2d6cdf;color:#fff;border:0;border-radius:4px}
 #st{font-family:monospace;color:#7d7}
</style>
<div id=bar>
 <input id=t placeholder="text to type into the runner">
 <button onclick="typ()">Type</button>
 <button onclick="k('return')">Return</button>
 <button onclick="k('esc')">Esc</button>
 <button onclick="k('tab')">Tab</button>
</div>
<img id=s src="/shot.png">
<div id=st></div>
<script>
const img=document.getElementById('s'), st=document.getElementById('st');
let scale=1;
function refresh(){ img.src='/shot.png?t='+Date.now(); }
img.onload=()=>{ scale=img.naturalWidth/img.clientWidth; };
setInterval(refresh,1200);
img.onclick=e=>{
  const r=img.getBoundingClientRect();
  const x=Math.round((e.clientX-r.left)*scale), y=Math.round((e.clientY-r.top)*scale);
  fetch('/click?x='+x+'&y='+y);
};
function typ(){ const v=document.getElementById('t').value; if(v) fetch('/type?t='+encodeURIComponent(v)); }
function k(c){ fetch('/kp?c='+c); }
document.getElementById('t').addEventListener('keydown',e=>{ if(e.key==='Enter'){typ(); e.preventDefault();} });
setInterval(()=>fetch('/state').then(r=>r.text()).then(t=>st.textContent=t),2000);
</script>"""


class H(BaseHTTPRequestHandler):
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

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/":
            return self._send(200, PAGE)
        if p == "/shot.png":
            f = "/tmp/live.png"
            run(f"screencapture -x {f}")
            try:
                return self._send(200, open(f, "rb").read(), "image/png")
            except FileNotFoundError:
                return self._send(200, b"", "image/png")
        if p == "/state":
            at = kc("com.neelmakhecha.milq.accessToken")
            rt = kc("com.neelmakhecha.milq.refreshToken")
            msg = f"accessToken={len(at)}B refreshToken={len(rt)}B"
            if at:
                msg = "ENROLLED  " + msg
            return self._send(200, msg, "text/plain")
        if p == "/tokens":
            out = {}
            for k in ("com.neelmakhecha.milq.auth", "com.neelmakhecha.milq.accessToken",
                      "com.neelmakhecha.milq.refreshToken"):
                out[k] = kc(k)
            import json
            return self._send(200, json.dumps(out), "application/json")
        return self._send(404, "no")

    def do_POST(self):
        return self.do_GET()

    def _q(self, name, default=""):
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(self.path).query)
        return q.get(name, [default])[0]

    def do_GET_click(self):
        pass


def patch():
    orig = H.do_GET

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/click":
            x, y = self._q("x"), self._q("y")
            run(f"{CLICK} c:{x},{y}")
            return self._send(200, "ok", "text/plain")
        if p == "/key":
            run(f'osascript -e \'tell application "System Events" to key code {self._q("c")}\'')
            return self._send(200, "ok", "text/plain")
        if p == "/type":
            raw = self._q("t")
            # cliclick types without needing System Events; osascript as fallback
            r = run(f"{CLICK} t:{raw}")
            if r.returncode != 0:
                esc = raw.replace("\\", "\\\\").replace('"', '\\"')
                run(f'osascript -e \'tell application "System Events" to keystroke "{esc}"\'')
            return self._send(200, "ok", "text/plain")
        if p == "/kp":
            # special keys through cliclick: return, esc, tab
            run(f"{CLICK} kp:{self._q('c')}")
            return self._send(200, "ok", "text/plain")
        return orig(self)
    H.do_GET = do_GET


if __name__ == "__main__":
    patch()
    port = int(os.environ.get("PORT", "8099"))
    print("listening on", port, flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
