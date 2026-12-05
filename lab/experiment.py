"""One run: fresh stack -> create customers -> erase 60 -> scan at fixed times after erasure."""
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import stack
from .conditions import CONDITIONS, SCAN_OFFSETS
from .synth import SubjectFactory, identifiers

CUSTOMER_FIELDS = ["full_name", "email", "phone", "birth_date", "iban", "street", "city", "postcode", "country"]


def seed(factory, n_background, n_erase, n_control, rng):
    """Create customers through the API and return the traced ones (to erase, or to keep as controls).
    The plan is generated from the seed first, so it is identical across conditions."""
    total = n_background + n_erase + n_control
    traced = set(rng.sample(range(total), n_erase + n_control))
    roles = iter(rng.sample(["erase"] * n_erase + ["control"] * n_control, n_erase + n_control))
    plan = []
    for i in range(total):
        p = factory.person()
        t = i in traced
        plan.append({"p": p, "role": next(roles) if t else None,
                     "orders": [factory.items() for _ in range(rng.randint(1, 3) if t else rng.randint(0, 2))],
                     "ticket": factory.ticket(p) if t or rng.random() < 0.3 else None,
                     "review": {"product_id": rng.randint(1, 200), **factory.review(p)} if t or rng.random() < 0.3 else None,
                     "view": t or rng.random() < 0.5})
    local = threading.local()

    def create(item):
        s = getattr(local, "s", None) or requests.Session()
        local.s = s
        api = stack.APP_URL
        cid = s.post(api + "/customers", json={k: item["p"][k] for k in CUSTOMER_FIELDS}, timeout=30).json()["id"]
        for items in item["orders"]:
            s.post(api + "/orders", json={"customer_id": cid, "items": items}, timeout=30).raise_for_status()
        if item["ticket"]:
            s.post(api + "/tickets", json={"customer_id": cid, **item["ticket"]}, timeout=30).raise_for_status()
        if item["review"]:
            s.post(api + "/reviews", json={"customer_id": cid, **item["review"]}, timeout=30).raise_for_status()
        if item["view"]:
            s.get(api + f"/customers/{cid}", timeout=30).raise_for_status()
        return cid

    with ThreadPoolExecutor(8) as ex:
        ids = list(ex.map(create, plan))
    return [{"customer_id": cid, "role": item["role"], "identifiers": identifiers(item["p"])}
            for cid, item in zip(ids, plan) if item["role"]]


def background_traffic(factory, stop, stats, rate=8.0):
    """Other customers keep using the shop while we observe."""
    s, ids = requests.Session(), []
    while not stop.is_set():
        try:
            r = random.random()
            if r < 0.25 or not ids:
                p = factory.person()
                ids.append(s.post(stack.APP_URL + "/customers", json={k: p[k] for k in CUSTOMER_FIELDS}, timeout=10).json()["id"])
            elif r < 0.65:
                s.post(stack.APP_URL + "/orders", json={"customer_id": random.choice(ids), "items": factory.items()}, timeout=10)
            else:
                s.get(stack.APP_URL + f"/customers/{random.choice(ids)}", timeout=10)
            stats["requests"] += 1
        except Exception:  # noqa: BLE001
            stats["errors"] += 1
        time.sleep(1 / rate)


def v1_check(subjects):
    """Verifier V1: ask the application whether the account still exists."""
    s = requests.Session()
    return {i: s.get(stack.APP_URL + "/customers/lookup", params={"email": x["identifiers"]["email"]}, timeout=10).ok
            for i, x in enumerate(subjects)}


def run(cond_key, rep, seed_value, out_root, n_background=600, n_erase=60, n_control=20, offsets=SCAN_OFFSETS, log=print):
    cond = CONDITIONS[cond_key]
    env = cond["env"]
    run_dir = out_root / cond_key / f"rep{rep}"
    run_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed_value)
    random.seed(seed_value)
    meta = {"condition": cond_key, "rep": rep, "seed": seed_value, "offsets": offsets}

    log(f"[{cond_key} rep{rep}] starting fresh stack")
    stack.down()
    stack.up(env)
    subjects = seed(SubjectFactory(seed_value), n_background, n_erase, n_control, rng)
    (run_dir / "subjects.json").write_text(json.dumps(subjects, indent=1), encoding="utf-8")

    log(f"[{cond_key} rep{rep}] backup and pre-erasure scan")
    stack.backup_now(env)
    stack.sync_and_checkpoint()
    stack.run_scanner(run_dir, "pre", env)

    log(f"[{cond_key} rep{rep}] erasing {n_erase} customers")
    s = requests.Session()
    meta["erasure_ms"] = [s.delete(stack.APP_URL + f"/customers/{x['customer_id']}/erasure", timeout=30).json()["ms"]
                          for x in subjects if x["role"] == "erase"]
    if cond["finalize"]:
        meta["finalizer_s"] = s.post(stack.APP_URL + "/admin/erasure/finalize", timeout=600).json()["seconds"]
    t_erased = time.time()

    stop, traffic = threading.Event(), {"requests": 0, "errors": 0}
    th = threading.Thread(target=background_traffic, args=(SubjectFactory(seed_value + 100_000), stop, traffic), daemon=True)
    th.start()
    try:
        for off in offsets:
            time.sleep(max(0.0, t_erased + off - time.time()))
            scan = stack.run_scanner(run_dir, f"t{off:04d}", env)
            log(f"[{cond_key} rep{rep}] scan at +{off}s took {scan['duration_s']:.1f}s")
    finally:
        stop.set()
        th.join(timeout=15)
    meta["v1_after"] = v1_check(subjects)
    meta["traffic"] = traffic
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return run_dir
