"""CLI:
  python -m courtly bookings [--org 13679]
  python -m courtly available 2026-12-11 [--org 13679 --sid 19342 --from 17 --to 21]
"""
import argparse
from datetime import date

from .client import Courtly


def main():
    p = argparse.ArgumentParser(prog="courtly")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bookings")
    b.add_argument("--org", type=int, default=13679)
    a = sub.add_parser("available")
    a.add_argument("date", nargs="?", default=date.today().isoformat())
    a.add_argument("--org", type=int, default=13679)
    a.add_argument("--sid", type=int, default=19342)
    a.add_argument("--from", dest="hour_from", type=int, default=0)
    a.add_argument("--to", dest="hour_to", type=int, default=24)
    args = p.parse_args()

    c = Courtly.from_chrome()
    if args.cmd == "bookings":
        for r in c.my_bookings(args.org):
            print(f"{r['ReservationStartDateTime'][:16]}  {r['TypeName']}  {r['CourtsDisplay']}  "
                  f"#{r['ReservationId']}  @ {r['OrganizationName']}")
    else:
        for t, courts in c.availability(args.org, args.sid, date.fromisoformat(args.date)).items():
            if args.hour_from <= t.hour < args.hour_to:
                print(f"{t:%a %m-%d %H:%M}  {len(courts):2d} free: {', '.join(courts)}")


if __name__ == "__main__":
    main()
