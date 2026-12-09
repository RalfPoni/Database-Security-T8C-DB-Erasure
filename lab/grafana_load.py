"""Load the result tables into the results database and start Grafana (http://localhost:3000)."""
import time

import pandas as pd
import psycopg

from . import stack
from .conditions import CONDITIONS, LOCATIONS

RESULTS_DSN = "postgresql://lab:lab-only-results@127.0.0.1:55434/results"
TABLES = ["rq1_residual_share", "rq1_per_subject", "rq2_timeseries", "rq3_verifiers", "rq3_by_encoding", "rq3_false_assurance"]


def load(conn, name, df):
    cols = ", ".join(f'"{c}" {"DOUBLE PRECISION" if pd.api.types.is_numeric_dtype(df[c]) else "TEXT"}' for c in df.columns)
    conn.execute(f'DROP TABLE IF EXISTS "{name}"')
    conn.execute(f'CREATE TABLE "{name}" ({cols})')
    with conn.cursor().copy(f'COPY "{name}" FROM STDIN') as cp:
        for row in df.itertuples(index=False):
            cp.write_row([None if isinstance(v, float) and pd.isna(v) else v for v in row])


def main():
    stack.compose("--profile", "viz", "up", "-d", "--wait", "results-db", "grafana")
    for _ in range(60):
        try:
            conn = psycopg.connect(RESULTS_DSN, autocommit=True)
            break
        except psycopg.OperationalError:
            time.sleep(1)
    else:
        raise RuntimeError("results-db not reachable")
    with conn:
        for name in TABLES:
            df = pd.read_csv(stack.RESULTS / "tables" / f"{name}.csv")
            if name == "rq2_timeseries":
                df["condition_label"] = df.condition.map(lambda c: CONDITIONS[c]["label"])
                df["location_label"] = df.location.map(LOCATIONS)
            load(conn, name, df)
    print("Grafana: http://localhost:3000 (dashboard 'T8-C Erasure Verification')")
