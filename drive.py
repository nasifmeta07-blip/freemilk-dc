"""Sign in to FreeMilk on a macOS runner through a residential proxy.

The app hands the Google flow to the default browser (Chrome), so after the
single click on "Sign in with Google" everything must go to Chrome - activating
FreeMilk again steals focus and the keystrokes are lost. Success is detected
only from the keychain.
"""
import os, subprocess, sys, time

EMAIL = os.environ["FM_EMAIL"]
PW = os.environ["FM_PW"]
GOOGLE_BTN = (250, 505)


def run(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def kc(service):
    return run(f'security find-generic-password -s "{service}" -w 2>/dev/null || true').stdout.strip()


def shot(tag):
    run(f"screencapture -x /tmp/{tag}.png")


def ocr_log(tag):
    t = run(f"tesseract /tmp/{tag}.png - --psm 6 2>/dev/null").stdout
    t = " ".join(t.split())
    print(f"  screen[{tag}]: {t[:220]}", flush=True)


def browser():
    # the default browser on the runner is Safari; a "Chrome is downloaded"
    # dialog can sit on top of it, so Escape is sent first
    run('osascript -e \'tell application "System Events" to key code 53\'')
    run('osascript -e \'tell application "Safari" to activate\'')


def type_text(s):
    esc = s.replace("\\", "\\\\").replace('"', '\\"')
    run(f'osascript -e \'tell application "System Events" to keystroke "{esc}"\'')


def enter():
    run('osascript -e \'tell application "System Events" to key code 36\'')


def main():
    run("open -a /Applications/FreeMilk.app")
    run('osascript -e \'tell application "FreeMilk" to activate\'')
    time.sleep(10)
    shot("01_welcome")
    run(f"cliclick c:{GOOGLE_BTN[0]},{GOOGLE_BTN[1]}")
    print("clicked google button", flush=True)

    # the browser opens the consent page; give it time, then work inside Chrome
    time.sleep(15)
    browser()
    time.sleep(3)
    shot("02_google_page")
    ocr_log("02_google_page")

    # Google autofocuses the identifier field
    type_text(EMAIL)
    time.sleep(1)
    enter()
    print("typed email", flush=True)
    time.sleep(10)
    browser()
    shot("03_after_email")
    ocr_log("03_after_email")

    # password field is autofocused on the next screen
    type_text(PW)
    time.sleep(1)
    enter()
    print("typed password", flush=True)
    time.sleep(8)
    browser()
    shot("04_after_password")
    ocr_log("04_after_password")

    # consent screens / phone-prompt: Enter advances the focused button
    for i in range(60):
        if kc("com.neelmakhecha.milq.accessToken"):
            print(f"SUCCESS after {i*5}s", flush=True)
            shot("05_ok")
            return 0
        browser()
        enter()
        time.sleep(3)
        if i % 8 == 0:
            shot(f"06_poll{i}")
            ocr_log(f"06_poll{i}")
    shot("07_final")
    print("gave up", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
