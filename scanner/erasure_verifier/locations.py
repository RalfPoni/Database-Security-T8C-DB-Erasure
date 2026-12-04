"""The eight storage locations the verifier inspects.

Each location yields (artifact_id, bytes, decoded); decoded is True when the bytes
come from a decoder (gzip, Redis LZF) rather than from the stored file as-is.
Docker volumes are mounted read-only under /scan.
"""
import os

import psycopg
import redis

from .decoders import gunzip, rdb_lzf_strings


def _files(*roots, skip=()):
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip]
            for f in sorted(filenames):
                p = os.path.join(dirpath, f)
                try:
                    with open(p, "rb") as fh:
                        yield p, fh.read()
                except OSError:
                    pass


def sql_tables(dsn):
    with psycopg.connect(dsn, connect_timeout=5, autocommit=True) as conn:
        tables = conn.execute("SELECT relname FROM pg_stat_user_tables ORDER BY 1").fetchall()
        for (table,) in tables:
            for ctid, js in conn.execute(f'SELECT ctid::text, row_to_json(t)::text FROM "{table}" t'):
                yield f"{table}:{ctid}", js.encode(), False


def redis_keys(url):
    r = redis.Redis.from_url(url, socket_timeout=5)
    for key in r.scan_iter(count=1000):
        value = r.get(key) if r.type(key) == b"string" else b""
        yield "key:" + key.decode("latin-1"), key + b" " + (value or b""), False


def raw(*roots, skip=()):
    for p, data in _files(*roots, skip=skip):
        yield p, data, False


def redis_files(root):
    for p, data in _files(root):
        yield p, data, False
        if data[:5] == b"REDIS":   # RDB file or RDB preamble of an AOF base file
            dec = rdb_lzf_strings(data)
            if dec:
                yield p + "#lzf", dec, True


def text_files(root):
    for p, data in _files(root):
        yield p, data, False
        if data[:2] == b"\x1f\x8b":
            dec = gunzip(data)
            if dec:
                yield p + "#gunzip", dec, True


def build_registry(env):
    return {
        "primary_tables": lambda: sql_tables(env["PRIMARY_DSN"]),
        "replica_tables": lambda: sql_tables(env["REPLICA_DSN"]),
        "redis_cache": lambda: redis_keys(env["REDIS_URL"]),
        "data_files": lambda: raw("/scan/primary/base"),
        "wal": lambda: raw("/scan/primary/pg_wal", "/scan/wal_archive", skip=("archive_status", "summaries")),
        "redis_persistence": lambda: redis_files("/scan/redis"),
        "app_logs": lambda: text_files("/scan/app_logs"),
        "backups": lambda: text_files("/scan/backups"),
    }
