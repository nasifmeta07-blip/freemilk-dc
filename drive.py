"""Sign in to FreeMilk on a macOS runner, driven by OCR of the screen.

The app opens a system auth sheet (not the default browser), so Chrome sees
nothing. We screenshot, OCR it, and click whatever it says we need: the
"Sign in with Google" button, the email field, the password field, then any
consent/continue button. Success is detected only from the keychain.
"""
import os, re, subprocess, sys, time

EMAIL = os.environ["FM_EMAIL"]
PW = os.environ["FM_PW"]
SHOTS = []


def run(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def keychain(service):
    return run(f'security find-generic-password -s "{service}" -w').stdout.strip()


def shot(tag):
    p = f"/tmp/{tag}.png"
    run(f"screencapture -x {p}")
    SHOTS.append(p)
    return p


def ocr(png):
    """Return list of (text, cx, cy) for OCR words."""
    out = run(f"tesseract {png} - tsv 2>/dev/null").stdout
    words = []
    for line in out.splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        try:
            x, y, w, h = int(f[6]), int(f[7]), int(f[8]), int(f[9])
            conf = float(f[10])
        except ValueError:
            continue
        if conf < 40:
            continue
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
    run("brew install --quiet cliclick >/dev/null 2>&1 || true")
    run("open -a /Applications/FreeMilk.app")
    run('osascript -e \'tell application "FreeMilk" to activate\'')
    time.sleep(6)
    print("app launched", flush=True)

    clicked_google = clicked_email = clicked_pw = False
    last_sig = ""

    for step in range(120):
        p = shot(f"s{step}")
        words = ocr(p)
        texts = " ".join(t for t, _, _ in words)
        sig = texts[:120]
        if sig != last_sig:
            print(step, "|", texts[:150], flush=True)
            last_sig = sig

        # keep the app in front, it can lose focus to the sheet owner
        run(f'osascript -e \'tell application "FreeMilk" to activate\'')

        # already done?
        if keychain("com.neelmakhecha.milq.accessToken"):
            print("SUCCESS access token stored", flush=True)
            return 0

        if "google" in texts.lower() and not clicked_google:
            hit = find(words, r"google")
            if hit:
                click(*hit)
                clicked_google = True
                print("clicked sign-in with google", flush=True)
                time.sleep(8)
                continue

        if find(words, r"email|phone") and not clicked_email:
            hit = find(words, r"^email$|email or phone")
            if hit:
                click(*hit)
                time.sleep(1)
                run(f'osascript -e \'tell application "System Events" to keystroke "{EMAIL}"\'')
                time.sleep(1)
                run('osascript -e \'tell application "System Events" to key code 36\'')
                clicked_email = True
                print("typed email", flush=True)
                time.sleep(6)
                continue

        if find(words, r"password|enter your password") and not clicked_pw:
            hit = find(words, r"password")
            if hit:
                click(*hit)
                time.sleep(1)
                run(f'osascript -e \'tell application "System Events" to keystroke "{PW}"\'')
                time.sleep(1)
                run('osascript -e \'tell application "System Events" to key code 36\'')
                clicked_pw = True
                print("typed password", flush=True)
                time.sleep(8)
                continue

        # consent / continue screens, and the phone-prompt "continue" button
        hit = find(words, r"^(continue|allow|next|yes|got it)$")
        if hit:
            click(*hit)
            print("clicked consent", flush=True)
            time.sleep(4)
            continue

        time.sleep(3)

    print("gave up", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
