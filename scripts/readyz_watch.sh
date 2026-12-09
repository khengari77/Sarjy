#!/usr/bin/env bash
# Readiness watch: fetch the live site's check and send a Telegram message when its state changes.
#
# Env: WATCH_URL (required), STATE_FILE (last state, "up" or "down"; missing means up), TELEGRAM_BOT_TOKEN and
# TELEGRAM_CHAT_ID (required), TEST_ALERT=true sends a test message too, ATTEMPTS (default 3) and RETRY_SECONDS
# (default 20) before calling it down, TELEGRAM_API (default https://api.telegram.org). Exit 1 when a message that
# had to go out did not; the state then stays as it was so the next run tries again.
set -uo pipefail

: "${WATCH_URL:?WATCH_URL is not set}"
: "${TELEGRAM_BOT_TOKEN:?TELEGRAM_BOT_TOKEN is not set}"
: "${TELEGRAM_CHAT_ID:?TELEGRAM_CHAT_ID is not set}"
STATE_FILE=${STATE_FILE:-.readyz-state}
ATTEMPTS=${ATTEMPTS:-3}
RETRY_SECONDS=${RETRY_SECONDS:-20}
TELEGRAM_API=${TELEGRAM_API:-https://api.telegram.org}

body=$(mktemp)
trap 'rm -f "$body"' EXIT

# Sets current (up/down) and detail (why it is down).
probe() {
  local code status
  for ((attempt = 1; attempt <= ATTEMPTS; attempt++)); do
    : >"$body" # curl leaves the file alone when it cannot connect; never read an earlier attempt's reply
    code=$(curl -sS -o "$body" --max-time 15 -w '%{http_code}' "$WATCH_URL" 2>/dev/null) || code=000
    if [ "$code" = 200 ]; then
      current=up
      return
    fi
    # The body is {"status": "..."}; plain grep, so the script needs nothing beyond bash, curl and coreutils.
    status=$(grep -o '"status" *: *"[a-z_]*"' "$body" | head -n 1 | sed 's/.*"\([a-z_]*\)"$/\1/')
    case "$status" in
      database_disk_full) detail="the database disk is full" ;;
      database_unavailable) detail="the database is down or not answering" ;;
      api_unavailable) detail="the API is not answering" ;;
      *) [ "$code" = 000 ] && detail="the site did not answer" || detail="HTTP $code" ;;
    esac
    [ "$attempt" -lt "$ATTEMPTS" ] && sleep "$RETRY_SECONDS"
  done
  current=down
}

send() {
  local code
  code=$(curl -sS -o /dev/null --max-time 15 -w '%{http_code}' \
    --data-urlencode "chat_id=$TELEGRAM_CHAT_ID" --data-urlencode "text=$1" \
    "$TELEGRAM_API/bot$TELEGRAM_BOT_TOKEN/sendMessage" 2>/dev/null) || code=000
  if [ "$code" != 200 ]; then
    echo "Telegram send failed: HTTP $code"
    return 1
  fi
}

current=down
detail=
probe
previous=$(cat "$STATE_FILE" 2>/dev/null || echo up)
echo "previous=$previous current=$current ${detail:+($detail)}"

if [ "${TEST_ALERT:-false}" = true ]; then
  send "Sarjy watch test: alerts reach you. Right now the site is $current${detail:+: $detail}." || exit 1
fi

if [ "$current" != "$previous" ]; then
  if [ "$current" = down ]; then
    message="Sarjy is DOWN: $detail. $WATCH_URL"
  else
    message="Sarjy is back up. $WATCH_URL"
  fi
  send "$message" || exit 1
fi
echo "$current" >"$STATE_FILE"
