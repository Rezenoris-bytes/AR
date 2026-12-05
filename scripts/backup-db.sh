#!/usr/bin/env bash
# Nightly backup of Postgres on this server: the Docker one (--profile db) or one installed with apt. Keeps 14 days locally and,
# if BACKUP_S3_BUCKET is set (and the server's IAM role may write to it), copies each dump to S3.
#   crontab -e  ->  30 2 * * * /home/ubuntu/collect-agent/scripts/backup-db.sh >> /home/ubuntu/backup.log 2>&1
# Restore:  docker compose -f docker-compose.prod.yml --env-file deploy.env exec -T postgres \
#             pg_restore -U postgres -d collect --clean --if-exists < backups/collect-YYYY-MM-DD.dump
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups && chmod 700 backups
f="backups/collect-$(date +%F).dump"
if docker compose -f docker-compose.prod.yml --env-file deploy.env ps --status running -q postgres 2>/dev/null | grep -q .; then
  docker compose -f docker-compose.prod.yml --env-file deploy.env exec -T postgres pg_dump -U postgres -Fc collect > "$f.tmp"
else
  sudo -u postgres pg_dump -Fc collect > "$f.tmp"   # PostgreSQL installed directly on the server
fi
mv "$f.tmp" "$f"
find backups -name 'collect-*.dump' -mtime +14 -delete
BUCKET=$(grep -E '^BACKUP_S3_BUCKET=' deploy.env | cut -d= -f2- || true)
if [ -n "${BUCKET:-}" ]; then
  aws s3 cp "$f" "s3://$BUCKET/db/$(basename "$f")" --only-show-errors --sse AES256
fi
echo "$(date -Is) backup ok: $f ($(du -h "$f" | cut -f1))"
