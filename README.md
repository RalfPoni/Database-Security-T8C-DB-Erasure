# T8-C: Is It Really Gone?

Verifying the completeness of personal data erasure across tables, logs, replicas and backups.

Lab stack (Docker Compose): PostgreSQL 16 primary with WAL archiving, a streaming replica,
Redis 7 with AOF persistence, and scheduled `pg_dump | gzip` backups.

```
docker compose up -d --wait
```
