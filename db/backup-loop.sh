#!/bin/bash
# Scheduled logical backups with count-based retention (lab clock is accelerated:
# one BACKUP_INTERVAL stands for one daily backup).
set -uo pipefail
INTERVAL="${BACKUP_INTERVAL:-60}"
RETAIN="${BACKUP_RETAIN:-4}"
mkdir -p /backups

take_backup() {
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  tmp="/backups/.dump-$ts.sql.gz.part"
  if pg_dump -h pg-primary -U shop_owner -d shop --no-owner | gzip -6 > "$tmp"; then
    mv "$tmp" "/backups/dump-$ts.sql.gz"
    echo "backup: wrote dump-$ts.sql.gz"
  else
    rm -f "$tmp"; echo "backup: failed"
  fi
  # retention: keep newest $RETAIN dumps
  ls -1t /backups/dump-*.sql.gz 2>/dev/null | tail -n +$((RETAIN + 1)) | xargs -r rm -f
}

# Allow the orchestrator to request an immediate backup by touching /backups/.now
while true; do
  take_backup
  for ((i = 0; i < INTERVAL; i++)); do
    if [ -f /backups/.now ]; then rm -f /backups/.now; break; fi
    sleep 1
  done
done
