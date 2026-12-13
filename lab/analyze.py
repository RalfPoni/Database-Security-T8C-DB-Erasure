"""Turn the raw scans into the tables and figures used in the paper and in Grafana.

V1 = application lookup, V2 = logical check (SQL, Redis keys, plain grep of logs/backups),
V3 = full verifier (all locations, encodings and decoders).
"""
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402

from .conditions import CONDITIONS, LOCATIONS, V2_LOCATIONS  # noqa: E402
from .stack import RESULTS  # noqa: E402

TABLES, FIGURES = RESULTS / "tables", RESULTS / "figures"
COLORS = ["#257de0", "#f47230", "#00b894"]   # categorical slots 1-3
INK, GRID = "#1f1f1f", "#e3e3e3"
FAMILY_LOCATIONS = {"postgres": {"primary_tables", "replica_tables", "data_files", "wal"},
                    "redis": {"redis_cache", "redis_persistence"},
                    "app_logs": {"app_logs"}, "backups": {"backups"}}


def wilson(k, n, z=1.96):
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def residuals(scan, v2=False):
    """{subject_idx: set(locations)} for one scan."""
    out = defaultdict(set)
    for subj, loc, _ident, variant, decoded, _n in scan["hits"]:
        if v2 and (loc not in V2_LOCATIONS or variant != "plain" or decoded):
            continue
        out[subj].add(loc)
    return out


def load_runs():
    runs = []
    for cond in CONDITIONS:
        for d in sorted((RESULTS / "raw" / cond).glob("rep*")):
            if not (d / "meta.json").exists():
                continue
            meta = json.loads((d / "meta.json").read_text())
            subjects = json.loads((d / "subjects.json").read_text())
            scans = {p.stem: json.loads(p.read_text()) for p in (d / "scans").glob("*.json")}
            runs.append({"cond": cond, "rep": meta["rep"], "meta": meta, "subjects": subjects, "scans": scans})
    return runs


def long_table(runs):
    """One row per (run, erased subject, scan, location): is a copy still there (V3)?"""
    rows = []
    for r in runs:
        erased = [i for i, s in enumerate(r["subjects"]) if s["role"] == "erase"]
        for label, scan in r["scans"].items():
            if label == "pre":
                continue
            res = residuals(scan)
            for i in erased:
                for loc in LOCATIONS:
                    rows.append({"condition": r["cond"], "rep": r["rep"], "subject": i, "offset": int(label[1:]),
                                 "location": loc, "present": loc in res[i]})
    return pd.DataFrame(rows)


def rq1(df):
    t0 = df[df.offset == 0]
    share = (t0.groupby(["location", "condition"]).present.mean() * 100).unstack()
    share = share.reindex(index=list(LOCATIONS), columns=[c for c in CONDITIONS if c in share.columns])
    share = share.rename(index=LOCATIONS, columns={c: CONDITIONS[c]["label"] for c in CONDITIONS})
    share.index.name, share.columns.name = "location", None
    per_subject = t0.groupby(["condition", "rep", "subject"]).present.sum().reset_index(name="locations")
    conds = [c for c in CONDITIONS if c in set(per_subject.condition)]
    summary = []
    for c in conds:
        x = per_subject[per_subject.condition == c]["locations"]
        k = int((x == 0).sum())
        lo, hi = wilson(k, len(x))
        summary.append({"condition": CONDITIONS[c]["label"], "n": len(x), "mean_locations": x.mean(), "sd": x.std(),
                        "fully_erased_pct": 100 * k / len(x), "ci_low": 100 * lo, "ci_high": 100 * hi})
    groups = {c: per_subject[per_subject.condition == c]["locations"] for c in conds}
    kw = stats.kruskal(*groups.values()) if len(conds) > 1 else None
    kw = {"H": kw.statistic, "p": kw.pvalue} if kw else {}
    pairs = []
    for a, b in combinations(conds, 2):
        u = stats.mannwhitneyu(groups[a], groups[b])
        pairs.append({"a": a, "b": b, "U": u.statistic, "p": u.pvalue})
    # Holm correction
    order = np.argsort([p["p"] for p in pairs])
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, pairs[i]["p"] * (len(pairs) - rank)))
        pairs[i]["p_holm"] = running
    return share, pd.DataFrame(summary), kw, pd.DataFrame(pairs)


def occurrences(runs):
    """Median occurrences of an erased subject's identifiers per location, before and right after erasure."""
    rows = []
    for r in runs:
        erased = [i for i, s in enumerate(r["subjects"]) if s["role"] == "erase"]
        for label in ("pre", "t0000"):
            counts = defaultdict(int)
            for subj, loc, _ident, _variant, _decoded, n in r["scans"][label]["hits"]:
                counts[(subj, loc)] += n
            for i in erased:
                for loc in LOCATIONS:
                    rows.append({"condition": r["cond"], "scan": "before" if label == "pre" else "after",
                                 "location": loc, "n": counts[(i, loc)]})
    df = pd.DataFrame(rows)
    out = df.groupby(["location", "condition", "scan"]).n.median().unstack(["condition", "scan"])
    return out.reindex(list(LOCATIONS)).rename(index=LOCATIONS)


def location_sizes(runs):
    """Mean bytes searched and seconds per location in the scan right after erasure."""
    rows = [{"location": loc, "mb": v["bytes"] / 1e6, "seconds": v["seconds"]}
            for r in runs for loc, v in r["scans"]["t0000"]["locations"].items()]
    out = pd.DataFrame(rows).groupby("location").mean()
    return out.reindex(list(LOCATIONS)).rename(index=LOCATIONS)


def rq2(df):
    per_rep = df.groupby(["condition", "location", "offset", "rep"]).present.mean().mul(100).reset_index()
    ts = per_rep.groupby(["condition", "location", "offset"]).present.agg(["mean", "std"]).reset_index()
    return ts


def false_assurance(runs):
    """On real erasures: how often does each verifier say 'erased' while V3 still finds a copy?"""
    rows = []
    for c in [c for c in CONDITIONS if any(r["cond"] == c for r in runs)]:
        n = v1_wrong = v2_wrong = v3_res = 0
        for r in (x for x in runs if x["cond"] == c):
            first = r["scans"]["t0000"]
            res3, res2 = residuals(first), residuals(first, v2=True)
            for i, s in enumerate(r["subjects"]):
                if s["role"] != "erase":
                    continue
                n += 1
                still = bool(res3[i])
                v3_res += still
                v1_wrong += still and not r["meta"]["v1_after"][str(i)]
                v2_wrong += still and not res2[i]
        rows.append({"condition": CONDITIONS[c]["label"], "n": n, "v3_residual_pct": 100 * v3_res / n,
                     "v1_false_assurance_pct": 100 * v1_wrong / n, "v2_false_assurance_pct": 100 * v2_wrong / n})
    return pd.DataFrame(rows)


def rq3():
    """Recall/precision of V1-V3 on planted copies."""
    rows = []
    for d in sorted((RESULTS / "eval").glob("rep*")):
        scan_p = d / "scans" / "eval.json"
        if not scan_p.exists():
            continue
        subjects = json.loads((d / "subjects.json").read_text())
        labels = {(x["subject"], x["family"]): x["encoding"] for x in json.loads((d / "labels.json").read_text())}
        scan = json.loads(scan_p.read_text())
        found3, found2 = residuals(scan), residuals(scan, v2=True)
        for i in range(len(subjects)):
            for fam, locs in FAMILY_LOCATIONS.items():
                rows.append({"rep": d.name, "subject": i, "family": fam, "planted": (i, fam) in labels,
                             "encoding": labels.get((i, fam)), "V1": False,  # fake subjects never exist in the shop
                             "V2": bool(found2[i] & locs), "V3": bool(found3[i] & locs)})
    ev = pd.DataFrame(rows)
    if ev.empty:
        return ev, pd.DataFrame(), pd.DataFrame(), {}
    summary = []
    for v in ["V1", "V2", "V3"]:
        tp = int((ev.planted & ev[v]).sum())
        fn = int((ev.planted & ~ev[v]).sum())
        fp = int((~ev.planted & ev[v]).sum())
        tn = int((~ev.planted & ~ev[v]).sum())
        lo, hi = wilson(tp, tp + fn)
        summary.append({"verifier": v, "TP": tp, "FN": fn, "FP": fp, "TN": tn, "recall": tp / (tp + fn),
                        "recall_ci_low": lo, "recall_ci_high": hi,
                        "precision": tp / (tp + fp) if tp + fp else np.nan, "fpr": fp / (fp + tn)})
    planted = ev[ev.planted]
    by_enc = planted.groupby(["family", "encoding"])[["V1", "V2", "V3"]].mean().mul(100).reset_index()
    b = int((planted.V3 & ~planted.V2).sum())   # V3 found, V2 missed
    c = int((planted.V2 & ~planted.V3).sum())
    mcnemar = {"v3_only": b, "v2_only": c, "p": stats.binomtest(b, b + c, 0.5).pvalue if b + c else 1.0}
    return ev, pd.DataFrame(summary), by_enc, mcnemar


# ---------------------------------------------------------------- figures
def _style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(GRID)
    ax.tick_params(colors=INK, labelsize=8)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def fig_residuals(share):
    fig, ax = plt.subplots(figsize=(3.5, 3.2))
    data = share.to_numpy()
    ax.imshow(data, cmap=matplotlib.colors.LinearSegmentedColormap.from_list("b", ["#f4f8fd", "#1757ac"]),
              vmin=0, vmax=100, aspect="auto")
    for (i, j), v in np.ndenumerate(data):
        ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=7.5, color="white" if v > 55 else INK)
    ax.set_xticks(range(len(share.columns)), [c.replace(" ", "\n") for c in share.columns], fontsize=7.5)
    ax.set_yticks(range(len(share)), share.index, fontsize=7.5)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.tight_layout()
    return fig


def fig_persistence(ts):
    fig, axes = plt.subplots(2, 4, figsize=(7.2, 3.6), sharex=True, sharey=True)
    for ax, (loc, name) in zip(axes.flat, LOCATIONS.items()):
        for k, c in enumerate(CONDITIONS):
            d = ts[(ts.condition == c) & (ts.location == loc)].sort_values("offset")
            # wider lines underneath, so conditions with identical values stay visible
            ax.plot(d.offset, d["mean"], color=COLORS[k], lw=[4.5, 2.5, 1.2][k], marker="os^"[k], ms=[7, 5, 3.5][k],
                    label=CONDITIONS[c]["label"], zorder=k + 2)
        ax.set_title(name, fontsize=8.5, color=INK)
        ax.set_ylim(-5, 105)
        ax.set_xticks([0, 90, 180, 300])
        _style(ax)
    for ax in axes[:, 0]:
        ax.set_ylabel("% of erased subjects", fontsize=8)
    for ax in axes[1]:
        ax.set_xlabel("seconds after erasure", fontsize=8)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, fontsize=8, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    return fig


ENCODING_LABEL = {("app_logs", "plain"): "Log line, plain", ("app_logs", "url"): "Log line, URL-encoded",
                  ("backups", "gzip"): "Backup, gzip", ("postgres", "base64_json"): "DB row, base64 in JSON",
                  ("postgres", "deleted_row"): "DB row, deleted", ("postgres", "plain"): "DB row, plain",
                  ("redis", "plain"): "Redis value, plain"}


def fig_recall(by_enc):
    """V2 vs V3 recall per planted encoding (V1 is 0 everywhere, stated in the caption)."""
    d = by_enc.assign(label=[ENCODING_LABEL.get((f, e), f"{f}, {e}") for f, e in zip(by_enc.family, by_enc.encoding)])
    d = d.sort_values("V2", kind="stable")
    y = np.arange(len(d))
    fig, ax = plt.subplots(figsize=(3.5, 2.6))
    for k, v in enumerate(["V2", "V3"]):
        ax.barh(y + (0.2 if k == 0 else -0.2), d[v], height=0.36, color=COLORS[k], label=f"{v} ({'logical' if v == 'V2' else 'full'})")
    ax.set_yticks(y, d.label, fontsize=7.5)
    ax.set_xlabel("planted copies found (%)", fontsize=8)
    ax.set_xlim(0, 100)
    ax.legend(fontsize=7, frameon=False, ncol=2, loc="lower center", bbox_to_anchor=(0.4, 1.0))
    _style(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    fig.tight_layout()
    return fig


def fig_occurrences(occ):
    """Occurrences per location before erasure (C1 run, same plan in all strategies) and right after it."""
    series = [("Before erasure", occ[("C1_complete", "before")], "#8a8f98")]
    series += [(CONDITIONS[c]["label"], occ[(c, "after")], COLORS[k]) for k, c in enumerate(CONDITIONS)]
    y = np.arange(len(occ))[::-1]
    h = 0.2
    fig, ax = plt.subplots(figsize=(3.5, 4.4))
    for k, (label, vals, color) in enumerate(series):
        yy = y + (1.5 - k) * h
        ax.barh(yy, vals, height=h * 0.9, color=color, label=label)
        for yv, v in zip(yy, vals):
            ax.text(v + 0.4, yv, f"{v:.0f}", va="center", fontsize=5.5, color=INK)
    ax.set_yticks(y, occ.index, fontsize=7.5)
    ax.set_xlabel("occurrences per customer (median)", fontsize=8)
    ax.set_xlim(0, 40)
    ax.legend(fontsize=6.5, frameon=False, ncol=2, loc="lower center", bbox_to_anchor=(0.4, 1.0))
    _style(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    fig.tight_layout()
    return fig


def save(fig, name):
    for ext in ("png", "pdf"):
        fig.savefig(FIGURES / f"{name}.{ext}", dpi=200)
    plt.close(fig)


def main():
    TABLES.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    runs = load_runs()
    df = long_table(runs)
    share, per_subject, kw, pairs = rq1(df)
    ts = rq2(df)
    fa = false_assurance(runs)
    ev, ev_summary, by_enc, mcnemar = rq3()

    share.round(1).to_csv(TABLES / "rq1_residual_share.csv")
    per_subject.round(2).to_csv(TABLES / "rq1_per_subject.csv", index=False)
    pairs.to_csv(TABLES / "rq1_pairwise.csv", index=False)
    ts.round(1).to_csv(TABLES / "rq2_timeseries.csv", index=False)
    fa.round(1).to_csv(TABLES / "rq3_false_assurance.csv", index=False)
    ev_summary.round(3).to_csv(TABLES / "rq3_verifiers.csv", index=False)
    by_enc.round(1).to_csv(TABLES / "rq3_by_encoding.csv", index=False)
    occ = occurrences(runs)
    occ.to_csv(TABLES / "rq1_occurrences.csv")
    location_sizes(runs).round(2).to_csv(TABLES / "locations.csv")
    scan_s = [s["duration_s"] for r in runs for s in r["scans"].values()]
    erase_ms = {CONDITIONS[r["cond"]]["label"]: [] for r in runs}
    for r in runs:
        erase_ms[CONDITIONS[r["cond"]]["label"]] += r["meta"]["erasure_ms"]
    summary = {"runs": len(runs), "kruskal": kw, "mcnemar_v3_vs_v2": mcnemar,
               "scan_seconds_mean": float(np.mean(scan_s)) if scan_s else None,
               "erasure_ms_median": {k: float(np.median(v)) for k, v in erase_ms.items()},
               "finalizer_s": [r["meta"].get("finalizer_s") for r in runs if "finalizer_s" in r["meta"]],
               "traffic": [r["meta"]["traffic"] for r in runs]}
    (TABLES / "summary.json").write_text(json.dumps(summary, indent=1, default=float))

    save(fig_residuals(share), "fig1_residuals")
    save(fig_persistence(ts), "fig2_persistence")
    save(fig_occurrences(occ), "fig4_occurrences")
    if not by_enc.empty:
        save(fig_recall(by_enc), "fig3_recall")
    print(share.round(1).to_string())
    print(per_subject.round(2).to_string(index=False))
    print(fa.round(1).to_string(index=False))
    print(ev_summary.round(3).to_string(index=False))
    print(json.dumps({"kruskal": kw, "mcnemar": mcnemar}, default=float))


if __name__ == "__main__":
    main()
