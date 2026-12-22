#!/usr/bin/env bash
# Smoke test of the public URL after a deploy (AC-10 deploy part; docs/deployment.md §6).
#
#   infra/azure/smoke.sh https://ca-hotelflow-web.<env>.centralindia.azurecontainerapps.io
#
# Retries for up to SMOKE_TIMEOUT_SECONDS (default 300) while the apps start from zero, then
# checks: the SPA, the hotel list with both demo hotels, each demo hotel's public page data and
# guest page. With SEED_DEMO_HOTELS=false only the SPA and the hotel list are checked. Sends no
# chat message, so a deploy spends no LLM quota.
set -euo pipefail

base="${1:?usage: smoke.sh <https://public-url>}"
base="${base%/}"
timeout="${SMOKE_TIMEOUT_SECONDS:-300}"
demo="$(echo "${SEED_DEMO_HOTELS:-true}" | tr '[:upper:]' '[:lower:]')"
body="$(mktemp)"

fetch() { # fetch <path>: body to $body, prints the HTTP status
  curl -sS -o "$body" -w '%{http_code}' --max-time 60 "$base$1" || echo 000
}

echo "waiting for $base (cold start, up to ${timeout}s)"
deadline=$((SECONDS + timeout))
until [ "$(fetch /api/hotels)" = 200 ]; do
  if [ $SECONDS -ge $deadline ]; then
    echo "::error::$base/api/hotels did not answer 200 within ${timeout}s"
    exit 1
  fi
  sleep 10
done

fail=0
check() { # check <path> <text that must be in the body>
  local status
  status=$(fetch "$1")
  if [ "$status" = 200 ] && grep -qF -- "$2" "$body"; then
    echo "ok   $1"
  else
    echo "::error::$1 answered $status without '$2'"
    fail=1
  fi
}

check / '<div id="root">'
check /api/hotels '['
if [ "$demo" = "true" ]; then
  check /api/hotels '"sunrise-inn"'
  check /api/hotels '"lakeview-retreat"'
  check /api/sunrise-inn/public '"Sunrise Inn"'
  check /api/lakeview-retreat/public '"Lakeview Retreat"'
  check /sunrise-inn '<div id="root">'
  check /lakeview-retreat '<div id="root">'
fi
exit $fail
