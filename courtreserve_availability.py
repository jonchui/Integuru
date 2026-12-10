"""Show open CourtReserve court slots for a date, using CourtReserve's own APIs.

Flow (from app.courtreserve.com.har, "Book Court" page):
  PortalNavigation/<org>                     -> JwtToken + RequestData   (see courtreserve_bookings.py)
  GET app  /Online/Reservations/Bookings/<org>?sId=<scheduler>
                                             -> courts, CostTypeId, OrganizationHours, MinInterval
  GET backend /api/scheduler/member-expanded -> every BOOKED block that day (reservations, events)
  free slots = each court's open hours minus its booked blocks

Usage: .venv/bin/python courtreserve_availability.py [YYYY-MM-DD] [--org 13679] [--sid 19342] [--from 17] [--to 21]
"""
import argparse
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import courtreserve_bookings as cr

TZ = "America/Denver"


def scheduler_config(session, org, sid):
    r = session.get(f"{cr.APP}/Online/Reservations/Bookings/{org}", params={"sId": sid},
                    headers={"x-requested-with": "XMLHttpRequest", "x-requested-by": "ReactApp",
                             "content-type": "application/json"})
    r.raise_for_status()
    return r.json()["Data"]["Model"]


def booked_blocks(session, org, sid, day, model, jwt, request_data):
    court_ids = ",".join(str(c["Id"]) for c in model["Courts"])
    payload = {
        "orgId": org, "selectedDate": day.isoformat(),
        "kendoDate": {"year": day.year, "month": day.month, "day": day.day},
        "timeZone": TZ, "browserTimeZone": TZ, "uiCulture": "en-US",
        "costTypeId": model["CostTypeId"], "customSchedulerId": sid, "selectedCourtIds": court_ids,
        "selectedInstructorIds": "", "isAdmin": False, "reservationMinInterval": model["MinInterval"],
        "memberIds": "", "memberFamilyId": None, "embedCodeId": None,
        "hideReservationDetailsOnMemberPortalScheduler": True, "openMatchesOnly": False,
        "requestData": request_data, "shortDto": True,
    }
    r = session.get(f"{cr.BACKEND}/api/scheduler/member-expanded",
                    params={"id": org, "jsonData": json.dumps(payload, separators=(",", ":")),
                            "RequestData": request_data},
                    headers={"authorization": f"Bearer {jwt}", "requestdata": request_data,
                             "x-requested-by": "ReactApp", "x-requested-with": "XMLHttpRequest",
                             "reactsubmit": "true", "uiculture": "en-US", "content-type": "application/json",
                             "origin": cr.APP, "referer": f"{cr.APP}/"})
    r.raise_for_status()
    return r.json()["Data"]


def open_hours(model, day):
    """Venue open/close for that weekday (OrganizationHours Day: 0=Sunday)."""
    weekday = (day.weekday() + 1) % 7
    for h in model["SchedulerDto"]["OrganizationHours"]:
        if h["Day"] == weekday:
            if h["IsClosed"]:
                return None
            ticks_to_td = lambda t: timedelta(microseconds=t // 10)  # .NET ticks are 100ns
            start = datetime.combine(day, datetime.min.time())
            return start + ticks_to_td(h["OpenTime"]), start + ticks_to_td(h["CloseTime"])
    return None


def free_slots(model, blocks, day, hour_from=None, hour_to=None):
    tz = ZoneInfo(TZ)
    hours = open_hours(model, day)
    if not hours:
        return {}
    opens, closes = (t.replace(tzinfo=tz) for t in hours)
    step = timedelta(minutes=model["MinInterval"] or 60)
    busy = {}
    for b in blocks:
        start = datetime.fromisoformat(b["Start"].replace("Z", "+00:00")).astimezone(tz)
        end = datetime.fromisoformat(b["End"].replace("Z", "+00:00")).astimezone(tz)
        busy.setdefault(b["CourtLabel"], []).append((start, end))
    now = datetime.now(tz)
    result = {}
    for court in model["Courts"]:
        label = court["Label"]
        if label.startswith("WAITLIST") or court.get("IsClosed") or court.get("CanBeBookedOnMemberPortal") is False:
            continue
        slots, t = [], opens
        while t + step <= closes:
            in_window = (hour_from is None or t.hour >= hour_from) and (hour_to is None or t.hour < hour_to)
            clash = any(s < t + step and t < e for s, e in busy.get(label, []))
            if in_window and not clash and t >= now:
                slots.append(t)
            t += step
        if slots:
            result[label] = slots
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("date", nargs="?", default=date.today().isoformat())
    p.add_argument("--org", type=int, default=13679)
    p.add_argument("--sid", type=int, default=19342, help="scheduler id (sId in the Book Court URL)")
    p.add_argument("--from", dest="hour_from", type=int)
    p.add_argument("--to", dest="hour_to", type=int)
    a = p.parse_args()
    day = date.fromisoformat(a.date)

    session = requests.Session()
    session.headers.update({"user-agent": cr.UA, "accept": "*/*", "accept-language": "en-US,en;q=0.9"})
    session.cookies = cr.chrome_cookies()
    jwt, request_data = cr.get_tokens(session, a.org)
    model = scheduler_config(session, a.org, a.sid)
    blocks = booked_blocks(session, a.org, a.sid, day, model, jwt, request_data)
    free = free_slots(model, blocks, day, a.hour_from, a.hour_to)

    print(f"{model.get('Name', 'courts')} on {day:%a %b %d}: {len(blocks)} booked blocks, "
          f"{sum(map(len, free.values()))} open court-hours")
    by_time = {}
    for label, slots in free.items():
        for s in slots:
            by_time.setdefault(s, []).append(label)
    for t in sorted(by_time):
        courts = sorted(by_time[t], key=lambda x: (len(x), x))
        print(f"  {t:%H:%M}  {len(courts):2d} free: {', '.join(courts)}")


if __name__ == "__main__":
    main()
