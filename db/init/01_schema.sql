-- Small e-commerce schema. Personal data is stored in several places on purpose:
-- the customer row, a shipping snapshot on orders, free text in tickets and reviews,
-- and a trigger-based audit log.

CREATE TABLE customers (
    id          BIGSERIAL PRIMARY KEY,
    full_name   TEXT,
    email       TEXT,
    phone       TEXT,
    birth_date  TEXT,
    iban        TEXT,
    street      TEXT,
    city        TEXT,
    postcode    TEXT,
    country     TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX customers_email_idx ON customers (lower(email));

CREATE TABLE products (
    id     BIGSERIAL PRIMARY KEY,
    name   TEXT NOT NULL,
    price  NUMERIC(10,2) NOT NULL
);

-- orders keep a copy of the shipping identity (as invoices usually do)
CREATE TABLE orders (
    id               BIGSERIAL PRIMARY KEY,
    customer_id      BIGINT REFERENCES customers(id) ON DELETE SET NULL,
    shipping_name    TEXT,
    shipping_address TEXT,
    contact_email    TEXT,
    total            NUMERIC(10,2) NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE order_items (
    id         BIGSERIAL PRIMARY KEY,
    order_id   BIGINT REFERENCES orders(id) ON DELETE CASCADE,
    product_id BIGINT REFERENCES products(id),
    qty        INT NOT NULL
);

CREATE TABLE support_tickets (
    id          BIGSERIAL PRIMARY KEY,
    customer_id BIGINT REFERENCES customers(id) ON DELETE SET NULL,
    subject     TEXT,
    message     TEXT,
    meta        JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE reviews (
    id          BIGSERIAL PRIMARY KEY,
    customer_id BIGINT REFERENCES customers(id) ON DELETE CASCADE,
    product_id  BIGINT REFERENCES products(id),
    rating      INT,
    body        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (
    id         BIGSERIAL PRIMARY KEY,
    table_name TEXT NOT NULL,
    op         TEXT NOT NULL,
    row_id     BIGINT,
    old_row    JSONB,
    new_row    JSONB,
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE FUNCTION audit_trigger() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO audit_log(table_name, op, row_id, new_row) VALUES (TG_TABLE_NAME, TG_OP, NEW.id, to_jsonb(NEW));
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        INSERT INTO audit_log(table_name, op, row_id, old_row, new_row) VALUES (TG_TABLE_NAME, TG_OP, NEW.id, to_jsonb(OLD), to_jsonb(NEW));
        RETURN NEW;
    ELSE
        INSERT INTO audit_log(table_name, op, row_id, old_row) VALUES (TG_TABLE_NAME, TG_OP, OLD.id, to_jsonb(OLD));
        RETURN OLD;
    END IF;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER customers_audit AFTER INSERT OR UPDATE OR DELETE ON customers
    FOR EACH ROW EXECUTE FUNCTION audit_trigger();
CREATE TRIGGER orders_audit AFTER INSERT OR UPDATE OR DELETE ON orders
    FOR EACH ROW EXECUTE FUNCTION audit_trigger();

INSERT INTO products(name, price)
SELECT 'Product ' || g, round((random() * 200 + 5)::numeric, 2) FROM generate_series(1, 200) g;
