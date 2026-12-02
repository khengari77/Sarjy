#!/usr/bin/env bash
# One container, two processes: the API on 127.0.0.1 only, and the web server in front of it.
#
# The web server's calls to the API never leave the container, so they cannot fail on the hosting platform's front
# door (issue #338). The public API app still serves the voice worker. If either process exits the container exits
# too, so the platform restarts both; a half-running container would serve "not available" forever.
set -uo pipefail

API_HOST=127.0.0.1
API_PORT="${SARJY_LOCAL_API_PORT:-8000}"
HEALTH_TIMEOUT_SECONDS="${SARJY_LOCAL_API_WAIT_SECONDS:-30}"

uvicorn app.main:create_app --factory --app-dir apps/api \
  --host "$API_HOST" --port "$API_PORT" --timeout-keep-alive 65 &
api=$!
web=""
checker=""

stop() {
  kill -TERM "$api" ${web:+"$web"} ${checker:+"$checker"} 2>/dev/null
  wait 2>/dev/null
}
trap 'stop; exit 143' TERM INT

# The web server answers every page with an account check against the API, so it starts only once the API answers.
# The check runs in the background so a TERM during startup is handled at once rather than after the wait.
python - "$API_HOST" "$API_PORT" "$HEALTH_TIMEOUT_SECONDS" "$api" <<'PY' &
import os, sys, time, urllib.request

host, port, timeout, pid = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
deadline = time.monotonic() + timeout
while time.monotonic() < deadline:
    try:
        os.kill(pid, 0)
    except OSError:
        sys.exit("local API exited before it answered")
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/healthz", timeout=2) as response:
            if response.status == 200:
                sys.exit(0)
    except OSError:
        pass
    time.sleep(0.2)
sys.exit("local API did not answer /healthz in time")
PY
checker=$!
if ! wait "$checker"; then
  echo "[sarjy] local API failed to start" >&2
  stop
  exit 1
fi

API_INTERNAL_URL="http://$API_HOST:$API_PORT" node server.js &
web=$!

wait -n "$api" "$web"
status=$?
echo "[sarjy] a process exited (status $status); stopping the container" >&2
stop
exit $((status == 0 ? 1 : status))
