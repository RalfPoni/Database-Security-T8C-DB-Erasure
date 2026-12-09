"""Entry point.

  python lab.py all            experiments + verifier check + analysis + Grafana
  python lab.py experiments    3 conditions x 3 repetitions (RQ1, RQ2)
  python lab.py eval           verifiers on planted copies with known ground truth (RQ3)
  python lab.py analyze        tables and figures in results/
  python lab.py grafana        load results into Grafana (http://localhost:3000)
  python lab.py smoke          quick end-to-end test at small scale
  python lab.py down           stop everything and delete the volumes
"""
import argparse
import time

from lab import stack
from lab.conditions import CONDITIONS

BASE_SEED = 20261206


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def experiments(a):
    from lab import experiment
    for rep in range(1, a.reps + 1):
        for c in CONDITIONS:
            if (stack.RESULTS / "raw" / c / f"rep{rep}" / "meta.json").exists() and not a.force:
                log(f"skip {c} rep{rep} (done)")
                continue
            experiment.run(c, rep, BASE_SEED + rep, stack.RESULTS / "raw", log=log)
    stack.down()


def evaluate(a):
    from lab import verifier_eval
    for rep in range(1, a.reps + 1):
        if (stack.RESULTS / "eval" / f"rep{rep}" / "scans" / "eval.json").exists() and not a.force:
            log(f"skip eval rep{rep} (done)")
            continue
        verifier_eval.run(rep, BASE_SEED + 1000 + rep, stack.RESULTS / "eval", log=log)
    stack.down()


def smoke(a):
    from lab import experiment
    for c in CONDITIONS:
        experiment.run(c, 1, BASE_SEED, stack.RESULTS / "smoke", n_background=40, n_erase=5, n_control=3,
                       offsets=[0, 20], log=log)
    stack.down()
    log("smoke OK -> results/smoke")


def analyze(a):
    from lab import analyze
    analyze.main()


def grafana(a):
    from lab import grafana_load
    grafana_load.main()


def down(a):
    stack.down()
    stack.compose("--profile", "viz", "down", "-v", check=False)


COMMANDS = {"experiments": experiments, "eval": evaluate, "analyze": analyze, "grafana": grafana,
            "smoke": smoke, "down": down}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["all", *COMMANDS])
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    for name in (["experiments", "eval", "analyze", "grafana"] if a.cmd == "all" else [a.cmd]):
        COMMANDS[name](a)


if __name__ == "__main__":
    main()
