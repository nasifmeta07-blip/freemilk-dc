"""Sign in to FreeMilk on a macOS runner through a residential proxy.

No OCR: the runner's virtual screen is a fixed 1024x768 and the app opens in a
fixed position, so the one click we need ("Sign in with Google") uses absolute
coordinates. Everything after that is keyboard only - Google autofocuses its
email and password fields, so Return commits each step.
"""
import os, re, subprocess, sys, time

EMAIL = os.environ["FM_EMAIL"]
PW = os.environ["FM_PW"]
GOOGLE_BTN = (250, 505)


def run(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def kc(service):
    return run(f'security find-generic-password -s "{service}" -w 2>/dev/null || true').stdout.strip()


def shot(tag):
    run(f"screencapture -x /tmp/{tag}.png")


def click(x, y):
    r = run(f"cliclick c:{x},{y}")
    if r.returncode != 0:
        print("cliclick failed:", r.stdout, r.stderr, flush=True)


def type_text(s):
    esc = s.replace("\\", "\\\\").replace('"', '\\"')
    run(f'osascript -e \'tell application "System Events" to keystroke "{esc}"\'')


def enter():
    run('osascript -e \'tell application "System Events" to key code 36\'')


def front():
    run('osascript -e \'tell application "FreeMilk" to activate\'')


def main():
    print("cliclick:", run("command -v cliclick").stdout.strip() or "MISSING", flush=True)
    run("open -a /Applications/FreeMilk.app")
    front()
    time.sleep(10)
    shot("01_welcome")

    click(*GOOGLE_BTN)
    print("clicked google button", flush=True)
    time.sleep(14)
    shot("02_after_click")

    front()
    type_text(EMAIL)
    time.sleep(1)
    enter()
    print("typed email", flush=True)
    time.sleep(10)
    shot("03_after_email")

    # wait for the password screen, then type into its focused field
    for i in range(12):
        front()
        time.sleep(4)
        shot(f"04_pw_wait{i}")
        if kc("com.neelmakhecha.milq.accessToken"):
            print("SUCCESS before password", flush=True)
            return 0
        if i == 2:
            type_text(PW)
            time.sleep(1)
            enter()
            print("typed password", flush=True)
        if i == 4:
            shot("05_after_password")

    # consent / nudge, then poll the keychain
    for i in range(45):
        front()
        enter()
        time.sleep(4)
        if kc("com.neelmakhecha.milq.accessToken"):
            print(f"SUCCESS after {i*4}s", flush=True)
            shot("06_ok")
            return 0
        if i % 5 == 0:
            shot(f"07_poll{i}")
    shot("08_final")
    print("gave up", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
