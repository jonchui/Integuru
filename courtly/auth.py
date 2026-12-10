"""Where the CourtReserve session cookie comes from.

The API only needs one cookie, `.AspNet.ApplicationCookie`, for app.courtreserve.com.
Cloudflare challenges scripted logins, so on a Mac we borrow it from Chrome.
An iOS app would get it from a WKWebView login instead; nothing else changes.
"""
import glob
import os

SESSION_COOKIE = ".AspNet.ApplicationCookie"
CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome")


def session_cookie_from_chrome():
    """Return the session cookie value from whichever Chrome profile is logged in to CourtReserve."""
    import browser_cookie3

    files = sorted(glob.glob(f"{CHROME_DIR}/*/Cookies"), key=os.path.getmtime, reverse=True)
    errors = []
    for cookie_file in files:
        try:
            for c in browser_cookie3.chrome(cookie_file=cookie_file, domain_name="courtreserve.com"):
                if c.name == SESSION_COOKIE and c.value:
                    return c.value
        except Exception as e:  # e.g. Keychain access denied when run from launchd
            errors.append(f"{cookie_file.split('/')[-2]}: {type(e).__name__}: {e}")
    raise RuntimeError(f"No CourtReserve login in Chrome ({len(files)} profiles checked). "
                       f"Log in at https://app.courtreserve.com first. {'; '.join(errors[:3])}")
