#!/usr/bin/env bash
# Voxy Call Router - one-shot health check across the whole stack.
# Usage: bash scripts/healthcheck.sh
set -uo pipefail

cd "$(dirname "$0")/.."
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

FAIL=0

check() {
  local name="$1"
  local cmd="$2"
  printf '%-45s' "$name"
  if eval "$cmd" > /tmp/voxy_healthcheck_out 2>&1; then
    echo "OK"
  else
    echo "FAIL"
    sed 's/^/    /' /tmp/voxy_healthcheck_out
    FAIL=1
  fi
}

check "docker compose services running" \
  "docker compose ps --status running --format '{{.Name}}' | grep -q router"

check "postgres accepting connections" \
  "docker compose exec -T postgres pg_isready -U \"${POSTGRES_USER:-voxy}\" -d \"${POSTGRES_DB:-voxy}\""

check "router /health (liveness)" \
  "curl -fsS http://127.0.0.1:8127/health"

check "router /ready (database connectivity)" \
  "curl -fsS http://127.0.0.1:8127/ready"

check "asterisk core uptime" \
  "docker compose exec -T asterisk asterisk -rx 'core show uptime'"

check "asterisk pjsip endpoints" \
  "docker compose exec -T asterisk asterisk -rx 'pjsip show endpoints'"

check "caddy responding" \
  "curl -fsSk -o /dev/null https://127.0.0.1:443 --resolve ${DOMAIN:-voxy.example.com}:443:127.0.0.1 || curl -fsS -o /dev/null http://127.0.0.1:80"

rm -f /tmp/voxy_healthcheck_out

if [ "$FAIL" -ne 0 ]; then
  echo
  echo "One or more checks FAILED. See docs/TROUBLESHOOTING.md."
  exit 1
fi

echo
echo "All checks passed."
