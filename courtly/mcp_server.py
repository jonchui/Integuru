"""courtly MCP server (streamable HTTP) for Claude connectors.

Env:
  COURTLY_SESSION_FILE  file holding the .AspNet.ApplicationCookie value (re-read on every call,
                        so a cookie sync takes effect without a restart). Default /root/courtly/session
  COURTLY_ALLOWED_HOST  public Host header to accept (e.g. forecast.picklewith.me)
  COURTLY_PORT          default 8110
The public URL carries the secret (nginx maps /courtly/<secret>/ -> this app); see deploy/README.md.
"""
import os
from datetime import date

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from .client import Courtly

SESSION_FILE = os.environ.get("COURTLY_SESSION_FILE", "/root/courtly/session")
RELISH, RELISH_COURTS = 13679, 19342

mcp = MCPServer("courtly", instructions=(
    "CourtReserve (pickleball venues): list Jon's upcoming court bookings and find open courts. "
    "Default venue is Relish Food Hall & Pickleball (org 13679, scheduler 19342). Times are America/Denver."))


def _client():
    with open(SESSION_FILE) as f:
        return Courtly(f.read().strip())


@mcp.tool()
def courtly_bookings(org_id: int = RELISH) -> list[dict]:
    """Upcoming CourtReserve reservations (next 30 days) at a venue."""
    return [{"reservation_id": r["ReservationId"], "start": r["ReservationStartDateTime"],
             "end": r["ReservationEndDateTime"], "type": r["TypeName"], "court": r["CourtsDisplay"],
             "venue": r["OrganizationName"],
             "players": [m["FullName"] for m in r.get("ReservationMembersList") or []]}
            for r in _client().my_bookings(org_id)]


@mcp.tool()
def courtly_available(day: str = "", from_hour: int = 0, to_hour: int = 24,
                      org_id: int = RELISH, scheduler_id: int = RELISH_COURTS) -> list[dict]:
    """Open court slots on a date (YYYY-MM-DD, default today), optionally only starts in [from_hour, to_hour)."""
    d = date.fromisoformat(day) if day else date.today()
    free = _client().availability(org_id, scheduler_id, d)
    return [{"start": t.strftime("%Y-%m-%d %H:%M"), "free_courts": courts}
            for t, courts in free.items() if from_hour <= t.hour < to_hour]


@mcp.tool()
def courtly_status(org_id: int = RELISH) -> dict:
    """Check the CourtReserve login is still valid (it expires every few days)."""
    try:
        p = _client().portal(org_id)
        return {"logged_in": True, "email": p.get("LoggedInEmail"), "venue": p.get("OrgName")}
    except Exception as e:  # expired cookie -> PermissionError
        return {"logged_in": False, "error": str(e), "fix": "Log in at app.courtreserve.com in Chrome on the Mac"}


def app():
    host = os.environ.get("COURTLY_ALLOWED_HOST", "localhost")
    return mcp.streamable_http_app(
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=[host, "127.0.0.1:*", "localhost:*"],
                                                     allowed_origins=[f"https://{host}", "https://claude.ai"]))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app(), host="127.0.0.1", port=int(os.environ.get("COURTLY_PORT", "8110")))
