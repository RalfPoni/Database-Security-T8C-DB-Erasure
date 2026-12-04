"""python -m erasure_verifier scan --subjects S.json --out OUT.json [--label L]

Output: {"label", "started", "duration_s", "locations": {name: {...}},
         "hits": [[subject_idx, location, ident, variant, decoded, occurrences], ...]}
Hits contain subject indexes only, never the identifiers themselves.
"""
import argparse
import json
import os
import sys
import time
from collections import defaultdict

from .locations import build_registry
from .patterns import Matcher


def scan(subjects):
    matcher = Matcher(subjects)
    started = time.time()
    stats, occ = {}, defaultdict(int)
    for name, gen in build_registry(os.environ).items():
        t0 = time.perf_counter()
        n_bytes, err = 0, None
        try:
            for _, data, decoded in gen():
                n_bytes += len(data)
                for tag, c in matcher.scan(data).items():
                    occ[(tag.subject, name, tag.ident, tag.variant, decoded)] += c
        except Exception as e:  # keep scanning the other locations
            err = f"{type(e).__name__}: {e}"
        stats[name] = {"bytes": n_bytes, "seconds": round(time.perf_counter() - t0, 3), "error": err}
    hits = [[*k, v] for k, v in sorted(occ.items())]
    return {"started": started, "duration_s": round(time.time() - started, 3), "locations": stats, "hits": hits}


def main():
    ap = argparse.ArgumentParser(prog="erasure_verifier")
    ap.add_argument("cmd", choices=["scan"])
    ap.add_argument("--subjects", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", default="")
    a = ap.parse_args()
    with open(a.subjects, encoding="utf-8") as fh:
        res = scan(json.load(fh))
    res["label"] = a.label
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh)
    print(f"scan {a.label}: {len(res['hits'])} hit groups in {res['duration_s']}s", file=sys.stderr)


if __name__ == "__main__":
    main()
