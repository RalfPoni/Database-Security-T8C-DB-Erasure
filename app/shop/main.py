"""Synthetic shop used as the system under test.

ERASURE_MODE selects how an erasure request is handled:
  naive     delete the customer row only
  complete  also clear order snapshots, tickets, reviews, audit rows and cache keys
  hardened  complete + finaliser (VACUUM FULL, CHECKPOINT, Redis AOF rewrite);
            run together with LOG_PII=0 so logs hold pseudonyms instead of personal data
"""
import hashlib
import json
import logging
import os
import time
from logging.handlers import RotatingFileHandler

import psycopg
import redis
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

ERASURE_MODE = os.environ.get("ERASURE_MODE", "naive")
LOG_PII = os.environ.get("LOG_PII", "1") == "1"
CACHE_TTL = int(os.environ.get("CACHE_TTL", "3600"))

os.makedirs("/var/log/app", exist_ok=True)
log = logging.getLogger("shop")
log.setLevel(logging.INFO)
_fh = RotatingFileHandler("/var/log/app/app.log", maxBytes=5_000_000, backupCount=5)
_fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
log.addHandler(_fh)


def pii(value):
    """What the log line contains for a personal-data value."""
    if LOG_PII:
        return value
    return "h:" + hashlib.sha256(("lab-salt:" + value.lower()).encode()).hexdigest()[:12]


pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=2, max_size=10, kwargs={"row_factory": dict_row}, open=True)
cache = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
app = FastAPI(title="T8-C shop")

PROFILE_FIELDS = ["id", "full_name", "email", "phone", "birth_date", "iban", "street", "city", "postcode", "country"]


class CustomerIn(BaseModel):
    full_name: str
    email: str
    phone: str
    birth_date: str
    iban: str
    street: str
    city: str
    postcode: str
    country: str


class Item(BaseModel):
    product_id: int
    qty: int


class OrderIn(BaseModel):
    customer_id: int
    items: list[Item]


class TicketIn(BaseModel):
    customer_id: int
    subject: str
    message: str


class ReviewIn(BaseModel):
    customer_id: int
    product_id: int
    rating: int
    body: str


def load_customer(cid):
    with pool.connection() as c:
        return c.execute("SELECT * FROM customers WHERE id=%s", (cid,)).fetchone()


@app.get("/health")
def health():
    return {"ok": True, "mode": ERASURE_MODE, "log_pii": LOG_PII}


@app.post("/customers")
def create_customer(c: CustomerIn):
    d = c.model_dump()
    with pool.connection() as conn:
        cid = conn.execute(
            "INSERT INTO customers(full_name, email, phone, birth_date, iban, street, city, postcode, country)"
            " VALUES (%(full_name)s, %(email)s, %(phone)s, %(birth_date)s, %(iban)s, %(street)s, %(city)s,"
            " %(postcode)s, %(country)s) RETURNING id", d).fetchone()["id"]
    log.info("customer created id=%s email=%s phone=%s", cid, pii(d["email"]), pii(d["phone"]))
    return {"id": cid}


@app.get("/customers/lookup")
def lookup(email: str):
    """Application-level existence check (verifier V1)."""
    with pool.connection() as c:
        row = c.execute("SELECT id FROM customers WHERE lower(email)=lower(%s)", (email,)).fetchone()
    if not row:
        raise HTTPException(404, "not found")
    return {"id": row["id"]}


@app.get("/customers/{cid}")
def get_customer(cid: int):
    hit = cache.get(f"customer:{cid}")
    if hit:
        return json.loads(hit)
    row = load_customer(cid)
    if not row:
        raise HTTPException(404, "not found")
    view = {k: row[k] for k in PROFILE_FIELDS}
    cache.set(f"customer:{cid}", json.dumps(view), ex=CACHE_TTL)
    cache.set(f"lookup:email:{view['email']}", cid, ex=CACHE_TTL)
    log.info("profile viewed id=%s email=%s", cid, pii(view["email"]))
    return view


@app.post("/orders")
def create_order(o: OrderIn):
    cust = load_customer(o.customer_id)
    if not cust:
        raise HTTPException(404, "customer not found")
    address = f"{cust['street']}, {cust['postcode']} {cust['city']}, {cust['country']}"
    with pool.connection() as c, c.transaction():
        total = sum(float(c.execute("SELECT price FROM products WHERE id=%s", (it.product_id,)).fetchone()["price"]) * it.qty
                    for it in o.items)
        oid = c.execute(
            "INSERT INTO orders(customer_id, shipping_name, shipping_address, contact_email, total)"
            " VALUES (%s,%s,%s,%s,%s) RETURNING id",
            (o.customer_id, cust["full_name"], address, cust["email"], round(total, 2))).fetchone()["id"]
        for it in o.items:
            c.execute("INSERT INTO order_items(order_id, product_id, qty) VALUES (%s,%s,%s)", (oid, it.product_id, it.qty))
    log.info("order placed id=%s customer=%s ship_to=%s", oid, o.customer_id, pii(cust["full_name"]))
    return {"id": oid}


@app.post("/tickets")
def create_ticket(t: TicketIn):
    cust = load_customer(t.customer_id)
    if not cust:
        raise HTTPException(404, "customer not found")
    meta = {"contact": cust["email"], "phone": cust["phone"], "channel": "web"}
    with pool.connection() as c:
        tid = c.execute("INSERT INTO support_tickets(customer_id, subject, message, meta) VALUES (%s,%s,%s,%s) RETURNING id",
                        (t.customer_id, t.subject, t.message, json.dumps(meta))).fetchone()["id"]
    log.info("ticket opened id=%s from=%s", tid, pii(cust["email"]))
    return {"id": tid}


@app.post("/reviews")
def create_review(r: ReviewIn):
    with pool.connection() as c:
        rid = c.execute("INSERT INTO reviews(customer_id, product_id, rating, body) VALUES (%s,%s,%s,%s) RETURNING id",
                        (r.customer_id, r.product_id, r.rating, r.body)).fetchone()["id"]
    return {"id": rid}


@app.delete("/customers/{cid}/erasure")
def erase(cid: int):
    """GDPR Art. 17 erasure request."""
    t0 = time.perf_counter()
    cust = load_customer(cid)
    if not cust:
        raise HTTPException(404, "not found")
    with pool.connection() as c, c.transaction():
        if ERASURE_MODE == "naive":
            c.execute("DELETE FROM customers WHERE id=%s", (cid,))
        else:
            order_ids = [r["id"] for r in c.execute("SELECT id FROM orders WHERE customer_id=%s", (cid,)).fetchall()]
            c.execute("UPDATE orders SET shipping_name=NULL, shipping_address=NULL, contact_email=NULL WHERE customer_id=%s", (cid,))
            c.execute("DELETE FROM support_tickets WHERE customer_id=%s", (cid,))
            c.execute("DELETE FROM reviews WHERE customer_id=%s", (cid,))
            c.execute("DELETE FROM customers WHERE id=%s", (cid,))
            # the audit trigger copied the rows; remove those copies too
            c.execute("DELETE FROM audit_log WHERE table_name='customers' AND row_id=%s", (cid,))
            if order_ids:
                c.execute("DELETE FROM audit_log WHERE table_name='orders' AND row_id = ANY(%s)", (order_ids,))
    if ERASURE_MODE != "naive":
        cache.delete(f"customer:{cid}", f"lookup:email:{cust['email']}")
    ms = (time.perf_counter() - t0) * 1000
    log.info("erasure done id=%s email=%s mode=%s", cid, pii(cust["email"]), ERASURE_MODE)
    return {"id": cid, "mode": ERASURE_MODE, "ms": ms}


@app.post("/admin/erasure/finalize")
def finalize():
    """Hardened mode: rewrite affected tables, checkpoint, and compact Redis persistence."""
    if ERASURE_MODE != "hardened":
        return {"skipped": True}
    t0 = time.perf_counter()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        for table in ["customers", "orders", "support_tickets", "reviews", "audit_log"]:
            c.execute(f"VACUUM (FULL, ANALYZE) {table}")
        c.execute("CHECKPOINT")
    for cmd in (cache.bgrewriteaof, cache.bgsave):
        try:
            cmd()
        except redis.ResponseError:
            pass  # a rewrite is already running
    return {"seconds": time.perf_counter() - t0}
