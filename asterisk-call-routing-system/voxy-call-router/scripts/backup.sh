#!/usr/bin/env bash
# Voxy Call Router - backup PostgreSQL data + Asterisk config to ./backups
# Usage: bash scripts/backup.sh
# Schedule daily with cron, e.g.:
#   0 3 * * * cd /opt/voxy-call-router && bash scripts/backup.sh >> /var/log/voxy-backup.log 2>&1
set -euo pipefail

cd "$(dirname "$0")/.."
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="./backups"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

mkdir -p "$BACKUP_DIR"

echo "[$(date -u -Iseconds)] Backing up PostgreSQL database..."
docker compose exec -T postgres pg_dump -U "${POSTGRES_USER:-voxy}" "${POSTGRES_DB:-voxy}" \
  | gzip > "${BACKUP_DIR}/voxy-db-${TIMESTAMP}.sql.gz"

echo "[$(date -u -Iseconds)] Backing up Asterisk + proxy configuration..."
tar czf "${BACKUP_DIR}/voxy-config-${TIMESTAMP}.tar.gz" \
  asterisk/*.conf asterisk/*.conf.example proxy/Caddyfile .env.example

echo "[$(date -u -Iseconds)] Pruning backups older than ${RETENTION_DAYS} days..."
find "$BACKUP_DIR" -type f -name 'voxy-*' -mtime +"${RETENTION_DAYS}" -print -delete

echo "[$(date -u -Iseconds)] Backup complete: ${BACKUP_DIR}"
ls -lh "$BACKUP_DIR" | tail -n 5
