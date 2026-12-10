"""List upcoming CourtReserve bookings by calling CourtReserve's own APIs directly.

Flow (from app.courtreserve.com.har):
  Chrome session cookie (.AspNet.ApplicationCookie, read from your Chrome profile)
    -> GET app  /Online/Portal/PortalNavigation/<org>   -> JwtToken + RequestData
    -> GET backend /api/my-bookings-portal/get-list     -> bookings JSON
       (Authorization: Bearer <JwtToken>, requestdata: <RequestData>)

Cloudflare challenges scripted logins, so log in once in normal Chrome and the script
reuses that session. `--login` tries a scripted login with Keychain credentials
(service "courtreserve"); it is currently blocked by Cloudflare.

Usage: .venv/bin/python courtreserve_bookings.py [org_id ...]   (default 13679 = Relish)
"""
import glob
import os
import re
import subprocess
import sys

import requests

APP = "https://app.courtreserve.com"
BACKEND = "https://backend.courtreserve.com"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")
CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome")


def chrome_cookies():
    """CourtReserve cookies from whichever Chrome profile is logged in."""
    import browser_cookie3
    for cookie_file in sorted(glob.glob(f"{CHROME_DIR}/*/Cookies"), key=os.path.getmtime, reverse=True):
        jar = browser_cookie3.chrome(cookie_file=cookie_file, domain_name="courtreserve.com")
        if any(c.name == ".AspNet.ApplicationCookie" for c in jar):
            return jar
    sys.exit("No logged-in CourtReserve session in any Chrome profile; log in at app.courtreserve.com first")


def keychain_login(service="courtreserve"):
    attrs = subprocess.run(["security", "find-generic-password", "-s", service],
                           capture_output=True, text=True, check=True).stdout
    account = re.search(r'"acct"<blob>="([^"]*)"', attrs).group(1)
    password = subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                              capture_output=True, text=True, check=True).stdout.rstrip("\n")
    return account, password


def login(session, email, password):
    r = session.post(f"{APP}/Account/Login",
                     json={"IsApiCall": True, "Username": email, "Password": password, "RememberMe": True},
                     headers={"reactsubmit": "true", "referer": f"{APP}/Account/Login", "origin": APP})
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("application/json"):
        sys.exit(f"Login blocked: HTTP {r.status_code} (cf-mitigated={r.headers.get('cf-mitigated')})")
    if not r.json().get("isValid"):
        sys.exit(f"Login rejected for {email}")


def get_tokens(session, org):
    """PortalNavigation returns the JWT and RequestData token the backend API needs."""
    r = session.get(f"{APP}/Online/Portal/PortalNavigation/{org}",
                    headers={"x-requested-by": "ReactApp", "x-requested-with": "XMLHttpRequest",
                             "content-type": "application/json", "referer": f"{APP}/Online/Portal/Index/{org}"})
    r.raise_for_status()
    data = r.json().get("data") or {}
    if not data.get("JwtToken"):
        sys.exit(f"Not logged in to org {org} (no JwtToken); log in again in Chrome")
    return data["JwtToken"], data["RequestData"]


def get_bookings(session, org, jwt, request_data):
    params = {
        "id": org,
        "requestData": request_data,  # already %-encoded; the site encodes it again
        "uiCulture": "en-US",
        "OrganizationId": org,
        "BookingTypesString": "1, 2, 3, 4, 5, 6",
        "DatesString": "30",
        "SkipRows": 0,
        "CustomDate_Start": "",
        "CustomDate_End": "",
        "IsCancelledView": "false",
        "FilterSelectedDates": "30",
    }
    r = session.get(f"{BACKEND}/api/my-bookings-portal/get-list", params=params,
                    headers={"authorization": f"Bearer {jwt}", "requestdata": request_data,
                             "x-requested-by": "ReactApp", "content-type": "application/json",
                             "origin": APP, "referer": f"{APP}/"})
    if r.status_code != 200:
        sys.exit(f"Bookings call failed for org {org}: HTTP {r.status_code} {r.text[:200]}")
    return r.json().get("Data", [])


def main():
    orgs = [int(a) for a in sys.argv[1:] if a.isdigit()] or [13679]
    session = requests.Session()
    session.headers.update({"user-agent": UA, "accept": "*/*", "accept-language": "en-US,en;q=0.9"})
    session.cookies = chrome_cookies()
    if "--login" in sys.argv:
        login(session, *keychain_login())
    for org in orgs:
        jwt, request_data = get_tokens(session, org)
        bookings = get_bookings(session, org, jwt, request_data)
        print(f"org {org}: {len(bookings)} upcoming")
        for b in bookings:
            print(f"  {b['ReservationStartDateTime'][:16]}  {b['TypeName']}  {b['CourtsDisplay']}  @ {b['OrganizationName']}")


if __name__ == "__main__":
    main()
