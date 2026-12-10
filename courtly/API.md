# CourtReserve API (as used by courtly)

Reverse-engineered from the CourtReserve member portal (Chrome HAR, Dec 2026). Unofficial; may change.

## Variables

| name | example | where it comes from |
|---|---|---|
| `SESSION` | `.AspNet.ApplicationCookie` value | logging in at app.courtreserve.com (browser / WKWebView) |
| `ORG` | `13679` (Relish) | venue portal URL `/Online/Portal/Index/<ORG>` |
| `SID` | `19342` (Indoor Pickleball Courts) | Book Court URL `?sId=<SID>` |
| `JWT`, `REQ` | — | call 1 (`JwtToken`, `RequestData`) |

Every call sends `User-Agent: <a real Chrome UA>`; without it Cloudflare returns 403.
`REQ` is already URL-encoded; send it as-is in headers, and encode it once more in query strings.

## 1. Tokens: `GET https://app.courtreserve.com/Online/Portal/PortalNavigation/{ORG}`

```
Cookie: .AspNet.ApplicationCookie={SESSION}
X-Requested-With: XMLHttpRequest
```
→ `data.JwtToken` (= `JWT`), `data.RequestData` (= `REQ`), `data.LoggedInEmail`, `data.OrgName`.
There's no `JwtToken` when the session has expired.

## 2. My bookings: `GET https://backend.courtreserve.com/api/my-bookings-portal/get-list`

```
Authorization: Bearer {JWT}
RequestData: {REQ}
X-Requested-By: ReactApp
Origin: https://app.courtreserve.com
```
Query: `id={ORG}&OrganizationId={ORG}&requestData={REQ}&uiCulture=en-US&BookingTypesString=1, 2, 3, 4, 5, 6&DatesString=30&FilterSelectedDates=30&SkipRows=0&CustomDate_Start=&CustomDate_End=&IsCancelledView=false`

→ `Data[]`: `ReservationId`, `ReservationStartDateTime`, `ReservationEndDateTime`, `TypeName`, `CourtsDisplay`, `ReservationMembersList[]`.

## 3. Scheduler config: `GET https://app.courtreserve.com/Online/Reservations/Bookings/{ORG}?sId={SID}`

```
Cookie: .AspNet.ApplicationCookie={SESSION}
X-Requested-With: XMLHttpRequest
X-Requested-By: ReactApp
Content-Type: application/json        <- without these you get the HTML page
```
→ `Data.Model`: `Courts[]` (`Id`, `Label`, `IsClosed`), `CostTypeId`, `MinInterval` (minutes),
`DaysACourtCanBeReservedInAdvance`, `SchedulerDto.OrganizationHours[]` (`Day` 0=Sun, `OpenTime`/`CloseTime` in .NET ticks = 100 ns since midnight).

## 4. Booked blocks for a day: `GET https://backend.courtreserve.com/api/scheduler/member-expanded`

Headers as in call 2. Query: `id={ORG}&RequestData={REQ}&jsonData=<URL-encoded JSON>`:
```json
{"orgId":13679,"selectedDate":"2026-12-11","kendoDate":{"year":2026,"month":12,"day":11},
 "timeZone":"America/Denver","browserTimeZone":"America/Denver","uiCulture":"en-US",
 "costTypeId":181024,"customSchedulerId":19342,"selectedCourtIds":"<comma-separated Courts[].Id>",
 "selectedInstructorIds":"","isAdmin":false,"reservationMinInterval":60,"memberIds":"",
 "memberFamilyId":null,"embedCodeId":null,"hideReservationDetailsOnMemberPortalScheduler":true,
 "openMatchesOnly":false,"requestData":"{REQ}","shortDto":true}
```
→ `Data[]`: **booked** blocks only: `CourtLabel`, `Start`/`End` (UTC), `IsEvent`, `ReservationType`.
Open slots = opening hours (call 3) minus these blocks, per court (matched on `CourtLabel`).

## 5. Book / 6. Cancel

Not captured yet. Record a booking more than 24 h out, plus its cancellation, in Chrome DevTools → Save all as HAR.
