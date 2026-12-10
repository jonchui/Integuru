"""Replay the pckl.bot bookings sync recorded in network_requests.har.

Dependency graph (from Integuru + HAR):
  session cookie (cookies.json)
    -> GET /courtreserve-login-stream  (SSE; server scrapes CourtReserve)
    -> GET /playbypoint-login-stream   (SSE; server scrapes PlayByPoint)
    -> GET /manage-bookings            (JSON; merged result)

Usage: .venv/bin/python replay_pcklbot_sync.py [cookies.json]
"""
import json
import sys
import time

import requests

BASE = "https://pckl.bot"
STREAMS = ("/courtreserve-login-stream", "/playbypoint-login-stream")


def load_session(cookie_path):
    with open(cookie_path) as f:
        cookies = json.load(f)
    session = requests.Session()
    for c in cookies:
        if "pckl.bot" in c.get("domain", ""):
            session.cookies.set(c["name"], c["value"], domain=c["domain"], path=c.get("path", "/"))
    return session


def read_stream(session, path):
    """Read an SSE stream to the end, printing progress; return its reservations payload."""
    reservations, event = None, "message"
    with session.get(BASE + path, headers={"Accept": "text/event-stream"}, stream=True, timeout=180) as r:
        r.raise_for_status()
        for raw in r.iter_lines(decode_unicode=True):
            if raw.startswith("event:"):
                event = raw[6:].strip()
            elif raw.startswith("data:"):
                data = raw[5:].strip()
                if event == "reservations":
                    reservations = json.loads(data)
                    print(f"  reservations: {reservations.get('total')} found")
                else:
                    print(f"  {event}: {data}")
                if event in ("done", "error"):
                    break
            elif not raw:
                event = "message"
    return reservations


def main():
    session = load_session(sys.argv[1] if len(sys.argv) > 1 else "cookies.json")
    for path in STREAMS:
        print(f"GET {path}")
        read_stream(session, path)
    r = session.get(f"{BASE}/manage-bookings", params={"_": int(time.time() * 1000)}, timeout=30)
    r.raise_for_status()
    upcoming = r.json().get("upcoming", [])
    print(f"\nmanage-bookings: {len(upcoming)} upcoming")
    for b in upcoming:
        print(f"  {b['start_time'][:16]}  {b['name']}  @ {b['location']}")


if __name__ == "__main__":
    main()
