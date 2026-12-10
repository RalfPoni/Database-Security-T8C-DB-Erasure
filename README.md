# T8-C: Is It Really Gone?

Verifying the completeness of personal data erasure across tables, logs, replicas and backups.

A small shop application stores synthetic customers (Faker) in PostgreSQL and caches them in Redis.
We erase 60 customers per run and check, with our own verifier, where their e-mail, phone number
or IBAN can still be found afterwards.

| Research question | How it is answered |
|---|---|
| RQ1: how many copies remain after erasure? | scan of 8 storage locations right after erasure, 3 erasure strategies |
| RQ2: how long do they persist? | scans 0, 30, 90, 180 and 300 s after erasure, with background traffic |
| RQ3: can verification be automated reliably? | three verifiers compared on planted copies with known ground truth |

## Lab

Docker Compose, all images pinned:

- PostgreSQL 16 primary with WAL archiving, and a streaming replica
- Redis 7 cache with AOF persistence
- `pg_dump | gzip` backups every 60 s, newest 4 kept
- shop API (FastAPI) writing application logs
- the verifier (`scanner/`), which mounts all volumes read-only
- Grafana and a small results database for the dashboards

Erasure strategies (`ERASURE_MODE`):

| Condition | What erasure does |
|---|---|
| C0 naive | deletes the customer row; logs contain personal data |
| C1 complete | also clears order copies, tickets, reviews, audit rows and cache keys |
| C2 hardened | C1 + pseudonymised logs + finaliser (VACUUM FULL, CHECKPOINT, Redis AOF rewrite) |

Verifiers:

- **V1**: ask the application whether the account still exists
- **V2**: logical check (SQL on all tables, Redis keys, plain-text grep of logs and backups)
- **V3**: our verifier (tables, data files, WAL and archive, Redis files, logs, backups; plain, URL-encoded and base64 forms; gzip and Redis LZF decoding)

## Running it

Requirements: Docker Desktop and Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python lab.py all                 # about an hour
```

`python lab.py all` runs the experiments (3 conditions x 3 repetitions) and the verifier
evaluation, writes tables and figures to `results/`, and opens the Grafana dashboard at
http://localhost:3000. Single steps: `experiments`, `eval`, `analyze`, `grafana`, `smoke`
(quick test), `down` (stop everything).

## Repository

```
docker-compose.yml   the lab
db/                  schema, replica and backup scripts
app/                 shop API
scanner/             erasure verifier
lab/                 experiment runner, verifier evaluation, analysis, Grafana loader
grafana/             dashboard and provisioning
results/             raw scans, tables and figures
paper/               paper (IEEE format)
```

## Ethics

Everything runs on local containers. All personal data is synthetic; the result files store
subject numbers and counts, not identifiers outside `subjects.json`.
