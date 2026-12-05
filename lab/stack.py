"""Helpers around `docker compose` for the lab stack."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import psycopg
import requests

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
APP_URL = "http://127.0.0.1:58000"
PRIMARY_DSN = "postgresql://shop_owner:lab-only-not-secret@127.0.0.1:55432/shop"
REPLICA_DSN = "postgresql://shop_owner:lab-only-not-secret@127.0.0.1:55433/shop"
CORE = ["pg-primary", "pg-replica", "redis", "app", "backup"]
DOCKER = shutil.which("docker") or r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"


def compose(*args, env=None, capture=True, check=True, timeout=900):
    return subprocess.run([DOCKER, "compose", *args], cwd=ROOT, env={**os.environ, **(env or {})},
                          check=check, timeout=timeout, capture_output=capture)


def exec_(service, *cmd, env=None, input_bytes=None):
    p = subprocess.run([DOCKER, "compose", "exec", "-T", service, *cmd], cwd=ROOT, env={**os.environ, **(env or {})},
                       input=input_bytes, capture_output=True, check=True, timeout=300)
    return p.stdout.decode("utf-8", "replace")


def down():
    compose("--profile", "tools", "down", "-v", "--remove-orphans", check=False)


def up(env):
    compose("up", "-d", "--build", "--wait", *CORE, env=env)
    _wait(lambda: requests.get(APP_URL + "/health", timeout=2).ok, "app")
    _wait(lambda: _sql(PRIMARY_DSN, "SELECT state FROM pg_stat_replication") == "streaming", "replication")


def _wait(check, what, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if check():
                return
        except Exception:  # noqa: BLE001 - service still starting
            pass
        time.sleep(1)
    raise RuntimeError(f"{what} not ready")


def _sql(dsn, q):
    with psycopg.connect(dsn, connect_timeout=3, autocommit=True) as c:
        cur = c.execute(q)
        row = cur.fetchone() if cur.description else None
    return row[0] if row else None


def sync_and_checkpoint():
    """Wait for the replica to catch up, then flush buffers so the files reflect the current state."""
    lsn = _sql(PRIMARY_DSN, "SELECT pg_current_wal_lsn()::text")
    _wait(lambda: _sql(REPLICA_DSN, f"SELECT pg_last_wal_replay_lsn() >= '{lsn}'::pg_lsn"), "replica catch-up", 60)
    for dsn in (PRIMARY_DSN, REPLICA_DSN):
        _sql(dsn, "CHECKPOINT")


def backup_now(env):
    """Ask the backup loop for an immediate dump and wait for it."""
    before = set(exec_("backup", "ls", "/backups", env=env).split())
    exec_("backup", "touch", "/backups/.now", env=env)
    _wait(lambda: any(f.endswith(".sql.gz") for f in set(exec_("backup", "ls", "/backups", env=env).split()) - before),
          "backup")


def run_scanner(run_dir: Path, label, env):
    rel = run_dir.relative_to(RESULTS).as_posix()
    compose("--profile", "tools", "run", "--rm", "--no-deps", "scanner", "scan",
            "--subjects", f"/results/{rel}/subjects.json", "--out", f"/results/{rel}/scans/{label}.json",
            "--label", label, env=env)
    return json.loads((run_dir / "scans" / f"{label}.json").read_text(encoding="utf-8"))
