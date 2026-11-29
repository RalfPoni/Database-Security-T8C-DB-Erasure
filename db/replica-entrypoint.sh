#!/bin/bash
# Streaming replica: clone the primary with pg_basebackup on first start.
set -euo pipefail
PGDATA=/var/lib/postgresql/data
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  echo "replica: cloning primary"
  chown -R postgres:postgres "$PGDATA"
  chmod 700 "$PGDATA"
  until gosu postgres pg_basebackup -h pg-primary -U replicator -D "$PGDATA" -R -X stream -S replica_slot -c fast; do
    echo "replica: waiting for primary"; sleep 2
    rm -rf "${PGDATA:?}"/*
  done
fi
chown -R postgres:postgres "$PGDATA"
chmod 700 "$PGDATA"
exec gosu postgres postgres -D "$PGDATA" -c hot_standby=on -c hba_file=/var/lib/postgresql/data/pg_hba.conf
