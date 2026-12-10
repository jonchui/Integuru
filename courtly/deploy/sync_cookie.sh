#!/bin/sh
# Mac -> VPS: push the CourtReserve session cookie from Chrome when it changes.
# Run by launchd (com.jonchui.courtly-cookie-sync.plist) every 15 min.
set -eu
REPO="$HOME/remote-hub/Integuru"
STATE="$HOME/.courtly"
VPS="root@76.13.122.158"
mkdir -p "$STATE"; chmod 700 "$STATE"
cd "$REPO"
NEW=$("$REPO/.venv/bin/python" -c 'from courtly.auth import session_cookie_from_chrome as s; print(s())' 2>"$STATE/last_error") || {
  echo "$(date) could not read CourtReserve cookie: $(tail -1 "$STATE/last_error")"; exit 0; }
HASH=$(printf %s "$NEW" | shasum -a 256 | cut -c1-16)
[ "$HASH" = "$(cat "$STATE/last_hash" 2>/dev/null || true)" ] && exit 0
printf %s "$NEW" | ssh -o BatchMode=yes -o ConnectTimeout=15 "$VPS" \
  'umask 077; cat > /root/courtly/session.tmp && mv /root/courtly/session.tmp /root/courtly/session'
echo "$HASH" > "$STATE/last_hash"
echo "$(date) pushed new CourtReserve session ($HASH)"
