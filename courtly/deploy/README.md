# Deploying courtly MCP (VPS 76.13.122.158)

```
Claude (iPhone/web) -> https://forecast.picklewith.me/courtly/<SECRET>/mcp
  -> nginx -> 127.0.0.1:8110 (courtly-mcp.service) -> CourtReserve
Mac launchd (sync_cookie.sh, every 15 min) -> /root/courtly/session
```

- Code: `/root/courtly/app` (git clone of jonchui/Integuru); venv `/root/courtly/.venv` (`requests mcp uvicorn`).
- Secret URL path: in the Mac Keychain as `courtly-mcp-url` (`security find-generic-password -s courtly-mcp-url -w`).
  It's the only auth: anyone with the URL can use the tools. Rotate it by editing the nginx location.
- nginx: a `location /courtly/<SECRET>/ { proxy_pass http://127.0.0.1:8110/; }` block in
  `/etc/nginx/sites-enabled/forecast.picklewith.me` (443 server).
- Update: `cd /root/courtly/app && git pull && systemctl restart courtly-mcp`.
- Login expired? Log in at app.courtreserve.com in Chrome on the Mac; the next sync pushes it.
  The `courtly_status` tool says whether the login is valid.
