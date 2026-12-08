import random, re
from datetime import date, timedelta
from faker import Faker

from app.db import get_conn, init_db, hash_password

DEMO_PASSWORD = "demo123"

ITEMS = [
    ("Wireless Mouse", 25.99), ("Mechanical Keyboard", 89.00),
    ("USB-C Hub", 34.50), ("Laptop Stand", 42.00),
    ("Noise-Cancelling Headphones", 149.99), ("Webcam", 59.99),
    ("Monitor 27in", 229.00), ("Phone Charger", 19.99),
]
STATUSES = ["processing", "shipped", "delivered", "delivered", "delivered", "cancelled"]

DOMAINS = ["gmail.com"] * 5 + ["outlook.com"] * 2 + ["yahoo.com"] * 2 + ["icloud.com", "hotmail.com"]
STYLES = ["{f}.{l}", "{f}{l}", "{f}_{l}", "{f}.{l}{n}", "{f}{l}{n}", "{f}{n}"]
HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "jr", "sr", "ii", "iii", "iv",
              "md", "dds", "phd", "dvm"}

WAREHOUSE = "Memphis, TN (warehouse)"
ROUTE = ["Memphis, TN", "Nashville, TN", "Louisville, KY", "Columbus, OH", "Pittsburgh, PA", "Newark, NJ"]


def make_email(name, used):
    parts = [p for p in name.replace(".", "").split() if p.lower() not in HONORIFICS] or ["customer"]
    f = re.sub(r"[^a-z]", "", parts[0].lower())
    l = re.sub(r"[^a-z]", "", parts[-1].lower())
    while True:
        local = random.choice(STYLES).format(f=f, l=l, n=random.randint(1, 99))
        email = f"{local}@{random.choice(DOMAINS)}"
        if email not in used:
            used.add(email)
            return email


def add_tracking(conn, oid, status, d0, delivered, today):
    """Builds a shipment journey that matches the order's status and dates."""
    day = lambda n: (d0 + timedelta(days=n)).isoformat()
    rows = [(oid, "Order placed", "Online", day(0))]

    if status == "cancelled":
        rows.append((oid, "Cancelled", None, day(1)))
    elif status == "processing":
        if oid % 2 == 0:                                   # half have reached packing
            rows.append((oid, "Packing", WAREHOUSE, day(0)))
    else:
        rows.append((oid, "Packing", WAREHOUSE, day(0)))
        rows.append((oid, "Shipped", WAREHOUSE, day(1)))
        if delivered:
            span = (delivered - d0).days
            rows.append((oid, "In transit", ROUTE[2], day(2)))
            if span >= 4:
                rows.append((oid, "In transit", ROUTE[4], day(span - 1)))
            rows.append((oid, "Out for delivery", "Local delivery facility", delivered.isoformat()))
            rows.append((oid, "Delivered", None, delivered.isoformat()))
        else:
            age = (today - d0).days
            if age >= 6:
                rows.append((oid, "Out for delivery", "Local delivery facility", today.isoformat()))
            else:
                rows.append((oid, "In transit", ROUTE[min(age - 1, len(ROUTE) - 1)], today.isoformat()))

    conn.executemany(
        "INSERT INTO shipment_events (order_id, stage, location, event_date) VALUES (?, ?, ?, ?)", rows)


def seed(n_customers=500, n_orders=2000, seed_value=42):
    random.seed(seed_value)
    Faker.seed(seed_value)
    fake = Faker()
    init_db(fresh=True)
    today = date.today()
    used_emails = set()

    with get_conn() as conn:
        for cid in range(1, n_customers + 1):
            name = fake.name()
            salt, digest = hash_password(DEMO_PASSWORD)
            conn.execute(
                "INSERT INTO customers (id, name, email, password_salt, password_hash) VALUES (?, ?, ?, ?, ?)",
                (cid, name, make_email(name, used_emails), salt, digest))

        for oid in range(1, n_orders + 1):
            item, price = random.choice(ITEMS)
            status = random.choice(STATUSES)
            delivered = None
            if status == "delivered":
                order_date = today - timedelta(days=random.randint(10, 90))
                delivered = order_date + timedelta(days=random.randint(3, 7))
            elif status == "shipped":
                order_date = today - timedelta(days=random.randint(3, 6))
            elif status == "processing":
                order_date = today - timedelta(days=random.randint(0, 2))
            else:
                order_date = today - timedelta(days=random.randint(1, 30))
            conn.execute(
                "INSERT INTO orders (id, customer_id, item, amount, status, order_date, delivered_date) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (oid, random.randint(1, n_customers), item, price, status,
                 order_date.isoformat(), delivered.isoformat() if delivered else None))
            add_tracking(conn, oid, status, order_date, delivered, today)

        print(f"Seeded {n_customers} customers and {n_orders} orders. Demo password for every account: {DEMO_PASSWORD}")
        print("\nTest accounts:")
        for label, where in [
            ("shipped order", "o.status = 'shipped'"),
            ("processing order", "o.status = 'processing'"),
            ("recent delivered order", "o.status = 'delivered' AND o.delivered_date >= date('now', '-25 day')"),
        ]:
            r = conn.execute(
                f"""SELECT c.email, o.id AS order_id, o.item, o.amount FROM orders o
                    JOIN customers c ON c.id = o.customer_id WHERE {where} LIMIT 1""").fetchone()
            print(f"  {label}: {r['email']}  (order {r['order_id']}, {r['item']}, ${r['amount']})")


if __name__ == "__main__":
    seed()
