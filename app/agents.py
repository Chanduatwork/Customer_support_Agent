import hashlib
import hmac
import os

from app.db import get_conn

DEMO_AGENTS = [
    ("Maria Chen", "maria.chen@example-store.com", "Support#Maria26"),
    ("David Okafor", "david.okafor@example-store.com", "Support#David26"),
    ("Priya Nair", "priya.nair@example-store.com", "Support#Priya26"),
]


def _hash(password, salt=None):
    salt = salt or os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 50_000
    ).hex()
    return salt, digest


def init():
    conn = get_conn()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS agents ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
            "email TEXT NOT NULL UNIQUE, password_salt TEXT NOT NULL, password_hash TEXT NOT NULL)"
        )
        if conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0] == 0:
            for name, email, password in DEMO_AGENTS:
                salt, digest = _hash(password)
                conn.execute(
                    "INSERT INTO agents (name, email, password_salt, password_hash) VALUES (?, ?, ?, ?)",
                    (name, email, salt, digest),
                )
        conn.commit()
    finally:
        conn.close()


def login_agent(email, password):
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT id, name, email, password_salt, password_hash FROM agents WHERE lower(email) = ?",
            (email.strip().lower(),),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    _, digest = _hash(password, row[3])
    if not hmac.compare_digest(digest, row[4]):
        return None
    return {"id": row[0], "name": row[1], "email": row[2]}
