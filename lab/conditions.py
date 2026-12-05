"""Experimental conditions and storage locations."""

BASE_ENV = {"ERASURE_MODE": "naive", "LOG_PII": "1", "CACHE_TTL": "3600",
            "BACKUP_INTERVAL": "60", "BACKUP_RETAIN": "4"}

CONDITIONS = {
    "C0_naive": {"label": "Naive delete", "env": {**BASE_ENV}, "finalize": False},
    "C1_complete": {"label": "Complete erasure", "env": {**BASE_ENV, "ERASURE_MODE": "complete"}, "finalize": False},
    "C2_hardened": {"label": "Hardened", "env": {**BASE_ENV, "ERASURE_MODE": "hardened", "LOG_PII": "0"}, "finalize": True},
}

LOCATIONS = {
    "primary_tables": "Primary tables",
    "replica_tables": "Replica tables",
    "redis_cache": "Redis cache",
    "data_files": "Data files",
    "wal": "WAL + archive",
    "redis_persistence": "Redis persistence",
    "app_logs": "App logs",
    "backups": "Backups",
}

# Verifier V2 (logical check): SQL on all tables, Redis keys, and plain-text grep of logs and backups
V2_LOCATIONS = {"primary_tables", "replica_tables", "redis_cache", "app_logs", "backups"}

SCAN_OFFSETS = [0, 30, 90, 180, 300]   # seconds after erasure
