#!/usr/bin/env bash
# Helper scripts for the Fetch.ai agent in fetch-agent/.
# Usage:
#   ./agent.sh local-test "build a random city"   # one-shot query through the full pipeline
#   ./agent.sh run                                # long-lived local agent (mailbox mode)
#   ./agent.sh smoke                              # unit/smoke tests
#   ./agent.sh curl                               # curl tests against the Convex God API
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PY="$ROOT/.venv/bin/python"
CONVEX_URL="${SYNDINERD_AGENT_URL:-https://ceaseless-caterpillar-556.eu-west-1.convex.site}"

# Load shared secrets into the environment when available
[ -f "$HOME/.syndinerd/set-vars.sh" ] && . "$HOME/.syndinerd/set-vars.sh"

cmd="${1:-}"
shift || true

case "$cmd" in
  local-test)
    query="${1:-status}"
    cd "$ROOT/fetch-agent"
    exec "$PY" agent.py --local-test "$query"
    ;;
  run)
    # A stale instance of this project's agent holds the port and makes
    # every new run crash with "[Errno 48] address already in use" — stop
    # it first, then verify the port is actually free.
    PORT="${AGENT_PORT:-8001}"
    STALE="$(pgrep -f "$ROOT/.venv/bin/python agent.py" 2>/dev/null || true)"
    if [ -n "$STALE" ]; then
      echo "Stopping stale agent instance(s): $STALE"
      kill $STALE 2>/dev/null || true
      sleep 1
    fi
    if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
      echo "Port $PORT is busy and no stale agent was found." >&2
      echo "Pick another with AGENT_PORT=<port>, e.g.:  AGENT_PORT=8002 ./agent.sh run" >&2
      exit 1
    fi
    cd "$ROOT/fetch-agent"
    echo "Starting long-lived agent (Ctrl+C to stop)..."
    exec "$PY" agent.py
    ;;
  smoke)
    cd "$ROOT/fetch-agent"
    exec "$PY" -m unittest test_smoke -v
    ;;
  curl)
    echo "== 1. /agent POST without key (expect 401 fail-closed)"
    curl -s -o /dev/null -w "HTTP %{http_code}\n" -X POST "$CONVEX_URL/agent" \
      -H "Content-Type: application/json" -d '{"code":"0x0","command":"status"}'

    if [ -n "${SYNDINERD_API_KEY:-}" ] && [ -n "${SYNDINERD_CODE:-}" ]; then
      echo "== 2. /agent POST with key (expect 200 + reply)"
      out=$(curl -s -X POST "$CONVEX_URL/agent" \
        -H "Content-Type: application/json" \
        -H "Authorization: Bearer $SYNDINERD_API_KEY" \
        -d "{\"code\":\"$SYNDINERD_CODE\",\"command\":\"status\"}")
      echo "${out:0:400}"
      echo "== 3. /agent/state GET (expect 200 + JSON)"
      out=$(curl -s "$CONVEX_URL/agent/state?code=$SYNDINERD_CODE" \
        -H "Authorization: Bearer $SYNDINERD_API_KEY")
      echo "${out:0:400}"
      echo "== 4. /agent/identity GET (expect 200 + JSON)"
      out=$(curl -s "$CONVEX_URL/agent/identity?code=$SYNDINERD_CODE" \
        -H "Authorization: Bearer $SYNDINERD_API_KEY")
      echo "${out:0:400}"
      echo
    else
      echo "== 2-4: skipped (SYNDINERD_API_KEY / SYNDINERD_CODE not set)"
    fi
    ;;
  *)
    echo "Usage: ./agent.sh {local-test [query] | run | smoke | curl}"
    exit 1
    ;;
esac
