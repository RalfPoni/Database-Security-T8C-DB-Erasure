"""RQ3: how well do the verifiers detect copies when we know exactly where they are?

We make 100 fake subjects that never go through the shop, plant copies of 60 of them
in one location each (with the encodings below) and leave 40 unplanted. Because these
subjects exist nowhere else, every hit and miss is known.
"""
import base64
import gzip
import json
import random
import time
import uuid
from urllib.parse import quote

import psycopg

from . import stack
from .conditions import CONDITIONS
from .experiment import seed
from .synth import SubjectFactory, identifiers

ENCODINGS = {
    "postgres": ["plain", "base64_json", "deleted_row"],
    "redis": ["plain"],
    "app_logs": ["plain", "url"],
    "backups": ["gzip"],
}


def plant(family, encoding, value, env, pg):
    if family == "postgres":
        if encoding == "base64_json":
            meta = json.dumps({"attachment": base64.b64encode(f"from: {value}\n".encode()).decode()})
            pg.execute("INSERT INTO support_tickets(subject, message, meta) VALUES ('note', 'see attachment', %s)", (meta,))
        else:
            rid = pg.execute("INSERT INTO support_tickets(subject, message, meta) VALUES ('note', %s, '{}') RETURNING id",
                             (f"Customer wrote from {value}",)).fetchone()[0]
            if encoding == "deleted_row":
                pg.execute("DELETE FROM support_tickets WHERE id=%s", (rid,))
    elif family == "redis":
        stack.exec_("redis", "redis-cli", "SET", f"note:{uuid.uuid4().hex[:12]}", value, env=env)
    elif family == "app_logs":
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = (f"{ts},000 INFO newsletter signup email={value}\n" if encoding == "plain"
                else f"{ts},000 INFO GET /customers/lookup?email={quote(value, safe='')} 404\n")
        stack.exec_("app", "sh", "-c", "cat >> /var/log/app/app.log", env=env, input_bytes=line.encode())
    elif family == "backups":
        dump = f"COPY public.support_tickets (id, subject, message) FROM stdin;\n1\tnote\tcontact {value}\n\\.\n"
        stack.exec_("backup", "sh", "-c", f"cat > /backups/dump-planted-{uuid.uuid4().hex[:8]}.sql.gz", env=env,
                    input_bytes=gzip.compress(dump.encode()))


def run(rep, seed_value, out_root, n_subjects=100, n_planted=60, log=print):
    env = CONDITIONS["C2_hardened"]["env"]
    run_dir = out_root / f"rep{rep}"
    run_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed_value)
    log(f"[eval rep{rep}] starting fresh stack")
    stack.down()
    stack.up(env)
    seed(SubjectFactory(seed_value), 200, 0, 0, rng)   # ordinary shop data around the planted copies
    # stop scheduled backups so planted database rows cannot leak into a new dump
    env = {**env, "BACKUP_INTERVAL": "100000"}
    stack.compose("up", "-d", "--no-deps", "--force-recreate", "--wait", "backup", env=env)
    time.sleep(10)   # let the start-up dump finish

    factory = SubjectFactory(seed_value + 555_555)
    subjects = [{"customer_id": None, "role": "fake", "identifiers": identifiers(factory.person())} for _ in range(n_subjects)]
    labels = []
    with psycopg.connect(stack.PRIMARY_DSN, autocommit=True) as pg:
        for idx in rng.sample(range(n_subjects), n_planted):
            family = rng.choice(list(ENCODINGS))
            encoding = rng.choice(ENCODINGS[family])
            ident = "email" if encoding == "url" else rng.choice(["email", "phone", "iban"])
            plant(family, encoding, subjects[idx]["identifiers"][ident], env, pg)
            labels.append({"subject": idx, "family": family, "encoding": encoding, "ident": ident})
        pg.execute("SELECT pg_switch_wal()")
    stack.exec_("redis", "redis-cli", "BGSAVE", env=env)
    time.sleep(3)
    stack.sync_and_checkpoint()
    (run_dir / "subjects.json").write_text(json.dumps(subjects, indent=1), encoding="utf-8")
    (run_dir / "labels.json").write_text(json.dumps(labels, indent=1), encoding="utf-8")
    stack.run_scanner(run_dir, "eval", env)
    log(f"[eval rep{rep}] done")
    return run_dir
