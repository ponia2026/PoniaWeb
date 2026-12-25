#!/usr/bin/env bash
# Acceptance run for the L3 ingest Worker.
#
#   ./test.sh                     local: fresh simulated D1, starts `wrangler dev`, runs every case
#   ./test.sh remote BASE_URL     against a deployed Worker (cases that touch D1 use --remote)
#
# L3_SCHEMA points at PoniaIdent's schema/l3-report-v1.json for the contract check
# (default: ../../PoniaIdent/schema/l3-report-v1.json). L3_EXPORT_TOKEN enables the export case.
set -euo pipefail
cd "$(dirname "$0")"

MODE="${1:-local}"
SCHEMA="${L3_SCHEMA:-../../PoniaIdent/schema/l3-report-v1.json}"
PORT="${L3_PORT:-8787}"

if [ "$MODE" = "local" ]; then
  BASE="http://127.0.0.1:$PORT"
  export L3_EXPORT_TOKEN="${L3_EXPORT_TOKEN:-local-export-token}"
  rm -rf .wrangler/state
  printf 'L3_EXPORT_TOKEN=%s\n' "$L3_EXPORT_TOKEN" > .dev.vars
  if curl -fsS "$BASE/v1/health" >/dev/null 2>&1; then
    echo "port $PORT is already serving; stop that server first" >&2
    exit 1
  fi
  npx wrangler d1 migrations apply ponia_l3 --local >/dev/null
  # Own process group, so the cleanup takes wrangler's child processes down too.
  setsid npx wrangler dev --local --port "$PORT" --test-scheduled >/tmp/ponia-l3-dev.$$.log 2>&1 &
  DEV=$!
  trap 'kill -- -$DEV 2>/dev/null || true; rm -f .dev.vars /tmp/ponia-l3-dev.$$.log' EXIT
  for _ in $(seq 1 60); do
    curl -fsS "$BASE/v1/health" >/dev/null 2>&1 && break
    sleep 1
  done
  curl -fsS "$BASE/v1/health" >/dev/null || { cat /tmp/ponia-l3-dev.$$.log; exit 1; }
else
  BASE="${2:?usage: ./test.sh remote BASE_URL}"
fi

status=0
python3 test/l3test.py --base "$BASE" --d1 "$MODE" --export-token "${L3_EXPORT_TOKEN:-}" || status=1

if [ -f "$SCHEMA" ]; then
  node test/contract.mjs --schema "$SCHEMA" --base "$BASE" || status=1
else
  echo "SKIP contract check: schema not found at $SCHEMA"
fi

PULL="${L3_PULL:-$(dirname "$SCHEMA")/../prototype/tools/l3_pull.py}"
if [ "$MODE" = "local" ] && [ -f "$PULL" ]; then
  # End to end with PoniaIdent's own puller; its output holds ids, so it lives in a temp dir only.
  PULLDIR=$(mktemp -d)
  today=$(date -u +%F)
  if out=$(python3 "$PULL" --out "$PULLDIR/raw" --since "$today" --until "$today" --base-url "$BASE" \
        --revoked "$PULLDIR/revoked.json" 2>&1) \
     && echo "$out" | grep -q ' 0 not valid' && echo "$out" | grep -q 'withdrawal list: [1-9]'; then
    echo "PASS 23 PoniaIdent l3_pull reads export and withdrawal list"
  else
    echo "FAIL 23 PoniaIdent l3_pull reads export and withdrawal list"; echo "$out"; status=1
  fi
  rm -rf "$PULLDIR"
else
  echo "SKIP 23 PoniaIdent l3_pull not found at $PULL"
fi

if [ "$MODE" = "local" ]; then
  curl -fsS "$BASE/__scheduled?cron=0+3+*+*+*" >/dev/null || true
  sleep 2
  cleaned=$(npx wrangler d1 execute ponia_l3 --local --json --command "SELECT COUNT(*) AS n FROM settings WHERE key = 'last_cleanup'" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["results"][0]["n"])')
  if [ "$cleaned" = "1" ]; then echo "PASS 20 daily cleanup ran"; else echo "FAIL 20 daily cleanup ran"; status=1; fi
fi

exit $status
