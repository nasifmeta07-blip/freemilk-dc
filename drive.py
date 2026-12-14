"""Sign in to FreeMilk on a macOS runner.

The app opens a system ASWebAuthenticationSession sheet (not the default
browser), so Chrome/CDP sees nothing. Instead we type into whatever the app
puts in front, and detect success purely from the login keychain: the app
writes com.neelmakhecha.milq.accessToken when enrolment worked.
"""
import os, subprocess, sys, time

EMAIL = os.environ["FM_EMAIL"]
PW = os.environ["FM_PW"]


def run(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def keychain(service):
    r = run(f'security find-generic-password -s "{service}" -w')
    return r.stdout.strip()


def types(text):
    # type into the frontmost window via System Events
    esc = text.replace('\\', '\\\\').replace('"', '\\"')
    run(f'osascript -e \'tell application "System Events" to keystroke "{esc}"\'')


def key(code):
    run(f'osascript -e \'tell application "System Events" to key code {code}\'')


def shot(name):
    run(f'screencapture -x /tmp/{name}.png')


def main():
    run("open -a /Applications/FreeMilk.app")
    print("app launched", flush=True)

    # The sign-in sheet appears a moment after launch; retry the keystrokes a
    # few times because focus can land late.
    for attempt in range(6):
        time.sleep(6)
        shot(f"a{attempt}")
        run('osascript -e \'tell application "FreeMilk" to activate\'')
        time.sleep(1)
        types(EMAIL)
        time.sleep(1)
        key(36)  # return
        print(f"attempt {attempt}: typed email", flush=True)
        time.sleep(5)
        # if we are already past the email field, the password box is next
        if "check your phone" in "":
            pass
        shot(f"b{attempt}")
        types(PW)
        time.sleep(1)
        key(36)
        print(f"attempt {attempt}: typed password", flush=True)

        # success = the app stored an access token
        for i in range(10):
            time.sleep(6)
            t = keychain("com.neelmakhecha.milq.accessToken")
            if t:
                print(f"SUCCESS accessToken len={len(t)}", flush=True)
                shot("ok")
                return 0
            if i == 4:
                shot(f"c{attempt}")
                # nudge consent buttons that may be focused
                key(36)
        print(f"attempt {attempt}: no token yet", flush=True)
    shot("final")
    return 1


if __name__ == "__main__":
    sys.exit(main())
