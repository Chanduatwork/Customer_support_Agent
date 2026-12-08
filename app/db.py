import hashlib, secrets, sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "support.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_salt TEXT,
    password_hash TEXT
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    item TEXT NOT NULL,
    amount REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN
        ('processing','shipped','delivered','cancelled','refunded')),
    order_date TEXT NOT NULL,
    delivered_date TEXT
);
CREATE TABLE IF NOT EXISTS shipment_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    stage TEXT NOT NULL,
    location TEXT,
    event_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS refunds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    amount REAL NOT NULL,
    reason TEXT,
    status TEXT NOT NULL CHECK (status IN
        ('approved','pending_approval','rejected')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER,
    summary TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_conn():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(fresh=False):
    """fresh=True drops every table first, so the database is rebuilt from scratch."""
    with get_conn() as conn:
        if fresh:
            for table in ["shipment_events", "refunds", "tickets", "orders", "customers"]:
                conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.executescript(SCHEMA)


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 50_000).hex()
    return salt, digest


def login(email, password):
    """Returns {'id', 'name'} if the email and password match, otherwise None."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, name, password_salt, password_hash FROM customers WHERE lower(email) = lower(?)",
            (email.strip(),)).fetchone()
    if row is None or not row["password_hash"]:
        return None
    _, digest = hash_password(password, row["password_salt"])
    if secrets.compare_digest(digest, row["password_hash"]):
        return {"id": row["id"], "name": row["name"]}
    return None
