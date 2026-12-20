#!/usr/bin/env bash
# Control the deployed SyndiNERD uAgent on Wasmer Edge.
#
# Usage: ./syndinerd_wasmer.sh <command>
#
# ADMIN_APIKEY is read from the environment for start/stop (never from .env).
set -euo pipefail

BASE_URL="${SYNDINERD_WASMER_URL:-https://syndinerd-agent.imperfectprotocol.ie}"

usage() {
  cat <<'EOF'
Usage: ./syndinerd_wasmer.sh <command>

Commands:
  start       POST /admin/start — reconnect mailbox / mark agent active (needs ADMIN_APIKEY)
  stop        POST /admin/stop  — disconnect mailbox / mark agent inactive (needs ADMIN_APIKEY)
  status      GET /             — health status + agent address + inspector URL
  inspector   GET /inspector    — print the Agentverse inspector URL
  info        GET /agent_info   — agent info (address, endpoints, protocols)
  ready       HEAD /submit      — readiness probe for the agent address
  help        Show this help

Environment:
  ADMIN_APIKEY       Required for start/stop (the agent's ADMIN_APIKEY)
  SYNDINERD_WASMER_URL Override base URL (default: https://syndinerd-agent.imperfectprotocol.ie)
EOF
}

require_admin_key() {
  if [ -z "${ADMIN_APIKEY:-}" ]; then
    echo "ADMIN_APIKEY is not set in the environment" >&2
    exit 1
  fi
}

admin_post() {
  local action="$1"
  require_admin_key
  local payload
  payload=$(python3 -c 'import json, os; print(json.dumps({"apikey": os.environ["ADMIN_APIKEY"]}))')
  curl -sS --max-time 30 -X POST \
    -H "Content-Type: application/json" \
    -d "$payload" \
    "$BASE_URL/admin/$action"
  echo
}

[ $# -eq 1 ] || { usage >&2; exit 2; }

case "$1" in
  help|-h|--help)
    usage
    ;;
  start)
    admin_post start
    ;;
  stop)
    admin_post stop
    ;;
  status)
    curl -sS --max-time 30 "$BASE_URL/"
    echo
    ;;
  inspector)
    body=$(curl -sS --max-time 30 "$BASE_URL/inspector")
    python3 -c 'import json, sys
try:
    print(json.loads(sys.argv[1]).get("url", sys.argv[1]))
except Exception:
    print(sys.argv[1])' "$body"
    ;;
  info)
    curl -sS --max-time 30 "$BASE_URL/agent_info"
    echo
    ;;
  ready)
    body=$(curl -sS --max-time 30 "$BASE_URL/agent_info")
    address=$(python3 -c 'import json, sys; print(json.loads(sys.argv[1]).get("address", ""))' "$body")
    if [ -z "$address" ]; then
      echo "could not read agent address from /agent_info" >&2
      exit 1
    fi
    curl -sS -I --max-time 30 -H "x-uagents-address: $address" "$BASE_URL/submit" | grep -iE "^(HTTP/|x-uagents-status:)"
    ;;
  *)
    echo "Unknown command: $1" >&2
    usage >&2
    exit 2
    ;;
esac
