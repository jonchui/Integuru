"""courtly: a tiny CourtReserve API client.

Every public method is exactly one HTTP request, with all headers written out,
so each one maps 1:1 to a Postman request, a Proxyman rule or a Swift URLRequest.
See API.md for the same calls as raw HTTP.

Terms:
  org_id        venue id, e.g. 13679 = Relish Food Hall & Pickleball
  scheduler_id  court scheduler id ("sId" in the Book Court URL), e.g. 19342
  jwt           short-lived bearer token for backend.courtreserve.com
  request_data  opaque per-session token CourtReserve also requires on backend calls
"""
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

APP = "https://app.courtreserve.com"
BACKEND = "https://backend.courtreserve.com"
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")


class Courtly:
    def __init__(self, session_cookie, timezone="America/Denver"):
        self.timezone = timezone
        self.http = requests.Session()
        self.http.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self.http.cookies.set(".AspNet.ApplicationCookie", session_cookie, domain="app.courtreserve.com")
        self._tokens = {}  # org_id -> (jwt, request_data)

    @classmethod
    def from_chrome(cls, **kw):
        from .auth import session_cookie_from_chrome
        return cls(session_cookie_from_chrome(), **kw)

    # ---- 1. tokens -------------------------------------------------------------------
    def portal(self, org_id):
        """GET app/Online/Portal/PortalNavigation/{org} -> org settings incl. JwtToken + RequestData."""
        r = self.http.get(f"{APP}/Online/Portal/PortalNavigation/{org_id}",
                          headers={"X-Requested-With": "XMLHttpRequest"})
        r.raise_for_status()
        data = r.json()["data"]
        if not data.get("JwtToken"):
            raise PermissionError("Not logged in (no JwtToken). Log in again in Chrome.")
        self._tokens[org_id] = (data["JwtToken"], data["RequestData"])
        return data

    def _backend_headers(self, org_id):
        if org_id not in self._tokens:
            self.portal(org_id)
        jwt, request_data = self._tokens[org_id]
        return {"Authorization": f"Bearer {jwt}", "RequestData": request_data,
                "X-Requested-By": "ReactApp", "Origin": APP, "Referer": f"{APP}/"}

    # ---- 2. reads --------------------------------------------------------------------
    def my_bookings(self, org_id, days=30, cancelled=False):
        """GET backend/api/my-bookings-portal/get-list -> your reservations at this venue."""
        headers = self._backend_headers(org_id)
        r = self.http.get(f"{BACKEND}/api/my-bookings-portal/get-list", headers=headers, params={
            "id": org_id, "OrganizationId": org_id, "requestData": headers["RequestData"],
            "uiCulture": "en-US", "BookingTypesString": "1, 2, 3, 4, 5, 6", "DatesString": str(days),
            "FilterSelectedDates": str(days), "SkipRows": 0, "CustomDate_Start": "", "CustomDate_End": "",
            "IsCancelledView": str(cancelled).lower(),
        })
        r.raise_for_status()
        return r.json()["Data"]

    def scheduler(self, org_id, scheduler_id):
        """GET app/Online/Reservations/Bookings/{org}?sId=.. -> courts, opening hours, slot length, cost type."""
        # Without Content-Type: application/json + X-Requested-By this URL returns the HTML page instead.
        r = self.http.get(f"{APP}/Online/Reservations/Bookings/{org_id}", params={"sId": scheduler_id},
                          headers={"X-Requested-With": "XMLHttpRequest", "X-Requested-By": "ReactApp",
                                   "Content-Type": "application/json"})
        r.raise_for_status()
        return r.json()["Data"]["Model"]

    def booked_blocks(self, org_id, scheduler_id, day, scheduler=None):
        """GET backend/api/scheduler/member-expanded -> every booked block (reservations + events) that day."""
        scheduler = scheduler or self.scheduler(org_id, scheduler_id)
        headers = self._backend_headers(org_id)
        query = {
            "orgId": org_id, "selectedDate": day.isoformat(),
            "kendoDate": {"year": day.year, "month": day.month, "day": day.day},
            "timeZone": self.timezone, "browserTimeZone": self.timezone, "uiCulture": "en-US",
            "costTypeId": scheduler["CostTypeId"], "customSchedulerId": scheduler_id,
            "selectedCourtIds": ",".join(str(c["Id"]) for c in scheduler["Courts"]),
            "selectedInstructorIds": "", "isAdmin": False, "reservationMinInterval": scheduler["MinInterval"],
            "memberIds": "", "memberFamilyId": None, "embedCodeId": None,
            "hideReservationDetailsOnMemberPortalScheduler": True, "openMatchesOnly": False,
            "requestData": headers["RequestData"], "shortDto": True,
        }
        r = self.http.get(f"{BACKEND}/api/scheduler/member-expanded", headers=headers, params={
            "id": org_id, "jsonData": json.dumps(query, separators=(",", ":")),
            "RequestData": headers["RequestData"],
        })
        r.raise_for_status()
        return r.json()["Data"]

    # ---- 3. derived (no HTTP of its own) ---------------------------------------------
    def availability(self, org_id, scheduler_id, day):
        """Open slots per court = opening hours minus booked blocks. Returns {datetime: [court labels]}."""
        tz = ZoneInfo(self.timezone)
        sched = self.scheduler(org_id, scheduler_id)
        blocks = self.booked_blocks(org_id, scheduler_id, day, sched)
        hours = _opening_hours(sched, day, tz)
        if not hours:
            return {}
        opens, closes = hours
        step = timedelta(minutes=sched["MinInterval"] or 60)
        busy = {}
        for b in blocks:
            busy.setdefault(b["CourtLabel"], []).append((_utc(b["Start"]).astimezone(tz), _utc(b["End"]).astimezone(tz)))
        now, free = datetime.now(tz), {}
        for court in sched["Courts"]:
            label = court["Label"]
            if label.startswith("WAITLIST") or court.get("IsClosed") or court.get("CanBeBookedOnMemberPortal") is False:
                continue
            t = opens
            while t + step <= closes:
                if t >= now and not any(s < t + step and t < e for s, e in busy.get(label, [])):
                    free.setdefault(t, []).append(label)
                t += step
        return dict(sorted(free.items()))

    # ---- 4. writes (need a recorded booking + cancel to fill in) ----------------------
    def book(self, org_id, scheduler_id, court_id, start, minutes=60):
        raise NotImplementedError("Record a booking in Chrome DevTools (HAR) to capture this call.")

    def cancel(self, org_id, reservation_id):
        raise NotImplementedError("Record a cancellation in Chrome DevTools (HAR) to capture this call.")


def _utc(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _opening_hours(sched, day, tz):
    """OrganizationHours uses Day 0=Sunday and .NET ticks (100ns) since midnight."""
    weekday = (day.weekday() + 1) % 7
    for h in sched["SchedulerDto"]["OrganizationHours"]:
        if h["Day"] == weekday and not h["IsClosed"]:
            midnight = datetime.combine(day, datetime.min.time(), tz)
            return (midnight + timedelta(microseconds=h["OpenTime"] // 10),
                    midnight + timedelta(microseconds=h["CloseTime"] // 10))
    return None
