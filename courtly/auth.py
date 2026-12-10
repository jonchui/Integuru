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

    for cookie_file in sorted(glob.glob(f"{CHROME_DIR}/*/Cookies"), key=os.path.getmtime, reverse=True):
        for c in browser_cookie3.chrome(cookie_file=cookie_file, domain_name="courtreserve.com"):
            if c.name == SESSION_COOKIE:
                return c.value
    raise RuntimeError("No CourtReserve login in Chrome. Log in at https://app.courtreserve.com first.")
