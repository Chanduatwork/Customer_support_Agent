from datetime import datetime

from app.db import get_conn


def _rows(sql, params=()):
    conn = get_conn()
    try:
        cur = conn.execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()


def _run(sql, params=()):
    conn = get_conn()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def init():
    _run(
        "CREATE TABLE IF NOT EXISTS chat_messages ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, "
        "role TEXT NOT NULL, name TEXT, content TEXT NOT NULL, created_at TEXT NOT NULL)"
    )
    _run(
        "CREATE TABLE IF NOT EXISTS chat_state ("
        "customer_id INTEGER PRIMARY KEY, status TEXT NOT NULL DEFAULT 'ai', agent_name TEXT)"
    )


def add_message(customer_id, role, name, content):
    _run(
        "INSERT INTO chat_messages (customer_id, role, name, content, created_at) VALUES (?, ?, ?, ?, ?)",
        (customer_id, role, name, content, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )


def get_messages(customer_id):
    return _rows(
        "SELECT id, role, name, content, created_at FROM chat_messages WHERE customer_id = ? ORDER BY id",
        (customer_id,),
    )


def history_for_agent(customer_id, limit=8):
    rows = _rows(
        "SELECT role, content FROM chat_messages WHERE customer_id = ? "
        "AND role IN ('user', 'assistant') ORDER BY id DESC LIMIT ?",
        (customer_id, limit),
    )
    return list(reversed(rows))


def get_state(customer_id):
    rows = _rows("SELECT status, agent_name FROM chat_state WHERE customer_id = ?", (customer_id,))
    return rows[0] if rows else {"status": "ai", "agent_name": None}


def set_state(customer_id, status, agent_name=None):
    _run(
        "INSERT INTO chat_state (customer_id, status, agent_name) VALUES (?, ?, ?) "
        "ON CONFLICT(customer_id) DO UPDATE SET status = excluded.status, agent_name = excluded.agent_name",
        (customer_id, status, agent_name),
    )


def active_chats():
    return _rows(
        "SELECT c.id, c.name, COALESCE(s.status, 'ai') AS status, s.agent_name, "
        "(SELECT MAX(id) FROM chat_messages WHERE customer_id = c.id) AS last_id "
        "FROM customers c "
        "JOIN (SELECT DISTINCT customer_id FROM chat_messages) m ON m.customer_id = c.id "
        "LEFT JOIN chat_state s ON s.customer_id = c.id "
        "ORDER BY CASE COALESCE(s.status, 'ai') WHEN 'waiting' THEN 0 WHEN 'human' THEN 1 ELSE 2 END, last_id DESC"
    )


def clear_all():
    _run("DELETE FROM chat_messages")
    _run("DELETE FROM chat_state")
