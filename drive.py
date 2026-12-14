"""Sign in to FreeMilk on a macOS runner through a residential proxy.

Google shows datacenter IPs a CAPTCHA, so the runner's system proxy points at
the user's home line (mitmproxy behind a TCP tunnel). The app opens a system
auth sheet; we OCR the screen and click what is there. Success is detected only
from the keychain (com.neelmakhecha.milq.accessToken), never from the UI.
"""
import os, re, subprocess, sys, time

EMAIL = os.environ["FM_EMAIL"]
PW = os.environ["FM_PW"]


def run(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def keychain(service):
    return run(f'security find-generic-password -s "{service}" -w 2>/dev/null || true').stdout.strip()


def shot(tag):
    p = f"/tmp/{tag}.png"
    run(f"screencapture -x {p}")
    return p


def ocr(png):
    out = run(f"tesseract {png} - tsv 2>/dev/null").stdout
    words = []
    for line in out.splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        try:
            x, y, w, h, conf = int(f[6]), int(f[7]), int(f[8]), int(f[9]), float(f[10])
        except ValueError:
            continue
        if conf >= 40:
            words.append((f[11], x + w // 2, y + h // 2))
    return words


def click(x, y):
    run(f"cliclick c:{x},{y}")


def find(words, pattern):
    rx = re.compile(pattern, re.I)
    for t, x, y in words:
        if rx.search(t):
            return x, y
    return None


def main():
    print("proxy egress:", run("curl -s -m 20 https://api.ipify.org").stdout.strip(), flush=True)
    run("open -a /Applications/FreeMilk.app")
    run('osascript -e \'tell application "FreeMilk" to activate\'')
    time.sleep(8)

    state = "start"
    google_clicked_at = 0.0

    for step in range(140):
        if keychain("com.neelmakhecha.milq.accessToken"):
            print("SUCCESS token stored", flush=True)
            shot("ok")
            return 0

        p = shot(f"s{step}")
        words = ocr(p)
        texts = " ".join(t for t, _, _ in words).lower()
        run('osascript -e \'tell application "FreeMilk" to activate\'')

        if step % 5 == 0:
            print(f"[{step}] ({state}) {texts[:110]}", flush=True)

        # 1. welcome screen -> click the Google button once
        if state == "start":
            hit = find(words, r"^google$")
            if hit:
                click(*hit)
                state = "google"
                google_clicked_at = time.time()
                print("clicked Sign in with Google", flush=True)
                time.sleep(10)
                continue
            if "sign in" in texts and "apple" in texts:
                time.sleep(3)
                continue

        # 2. google account screen: email
        if state in ("google", "email") and time.time() - google_clicked_at > 8:
            if find(words, r"^email$|email or phone") and not find(words, r"password"):
                hit = find(words, r"^email$|email or phone")
                click(*hit)
                time.sleep(1)
                run(f'osascript -e \'tell application "System Events" to keystroke "{EMAIL}"\'')
                time.sleep(1)
                run('osascript -e \'tell application "System Events" to key code 36\'')
                state = "emaildone"
                print("typed email", flush=True)
                time.sleep(8)
                continue

        # 3. password
        if state in ("emaildone", "password") and find(words, r"password"):
            hit = find(words, r"password")
            if hit:
                click(*hit)
                time.sleep(1)
                run(f'osascript -e \'tell application "System Events" to keystroke "{PW}"\'')
                time.sleep(1)
                run('osascript -e \'tell application "System Events" to key code 36\'')
                state = "passworddone"
                print("typed password", flush=True)
                time.sleep(10)
                continue

        # 4. consent / continue
        hit = find(words, r"^(continue|allow|next|yes|got it|not now|confirm)$")
        if hit and state in ("passworddone", "emaildone"):
            click(*hit)
            print("clicked consent", flush=True)
            time.sleep(5)
            continue

        if "captcha" in texts or "unusual traffic" in texts:
            print("CAPTCHA on screen", flush=True)

        time.sleep(3)

    shot("final")
    print("gave up", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
