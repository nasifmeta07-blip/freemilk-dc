import os, subprocess, sys, time
from playwright.sync_api import sync_playwright

EMAIL = os.environ["FM_EMAIL"]
PW = os.environ["FM_PW"]

def sh(cmd, **kw):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True, **kw)


def main():
    # Chrome with a debugging port, same profile Playwright will attach to
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    proc = subprocess.Popen(
        [chrome, "--remote-debugging-port=9222", "--user-data-dir=/tmp/cp",
         "--no-first-run", "--no-default-browser-check", "--disable-gpu"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4)

    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = b.contexts[0]
        print("chrome attached", flush=True)

        # launch the app; it opens the Google consent page in the default browser
        sh("open -a /Applications/FreeMilk.app")
        print("app launched", flush=True)

        # follow pages until a Google account page shows up
        pg = None
        for _ in range(60):
            pages = [x for x in ctx.pages]
            for x in pages:
                if "accounts.google.com" in x.url:
                    pg = x
                    break
            if pg:
                break
            time.sleep(2)
        if not pg:
            print("no google page; pages:", [x.url for x in ctx.pages], flush=True)
            return 1
        print("google page:", pg.url, flush=True)

        # email step
        try:
            pg.fill('input[type="email"]', EMAIL, timeout=20000)
            pg.keyboard.press("Enter")
            pg.wait_for_timeout(4000)
        except Exception as e:
            print("email step:", e, flush=True)
        if "challenge" in pg.url or pg.query_selector("#totpPin, input[name=totpPin]"):
            print("NEEDS_2FA", flush=True)

        # password step
        try:
            pg.wait_for_selector('input[type="password"]', timeout=20000)
            pg.fill('input[type="password"]', PW)
            pg.keyboard.press("Enter")
            pg.wait_for_timeout(6000)
        except Exception as e:
            print("pw step:", e, flush=True)

        # consent screens
        for _ in range(6):
            for sel in ('button:has-text("Continue")', 'button:has-text("Allow")',
                        'button:has-text("Weiter")', "#submit_approve_access"):
                el = pg.query_selector(sel)
                if el and el.is_visible():
                    el.click()
                    pg.wait_for_timeout(3000)
            if "milq" in pg.url or "localhost" in pg.url or "googleusercontent" in pg.url:
                break
            pg.wait_for_timeout(2000)
        print("final url:", pg.url, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
