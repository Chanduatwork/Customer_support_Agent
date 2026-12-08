from datetime import date
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.db import get_conn
from app.guardrails import (
    REFUND_AUTO_LIMIT,
    REFUND_WINDOW_DAYS,
    TOOLS_NEEDING_VERIFICATION,
    GuardrailError,
    get_owned_order,
    require_verified,
)
from app import rag


def _rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _latest_event(conn, order_id):
    rows = _rows(
        conn,
        "SELECT stage, location, event_date FROM shipment_events "
        "WHERE order_id = ? ORDER BY event_date DESC, id DESC LIMIT 1",
        (order_id,),
    )
    return rows[0] if rows else None


def _refund_for(conn, order_id):
    rows = _rows(
        conn,
        "SELECT id, amount, status, reason, created_at FROM refunds WHERE order_id = ? LIMIT 1",
        (order_id,),
    )
    return rows[0] if rows else None


class VerifyArgs(BaseModel):
    email: str


class NoArgs(BaseModel):
    pass


class OrderArgs(BaseModel):
    order_id: int


class RefundArgs(BaseModel):
    order_id: int
    reason: str = "Customer request"


class EscalateArgs(BaseModel):
    summary: str
    priority: Literal["low", "normal", "high"] = "normal"


class SearchArgs(BaseModel):
    query: str


def verify_customer(session, args):
    conn = get_conn()
    try:
        rows = _rows(
            conn,
            "SELECT id, name FROM customers WHERE lower(email) = ?",
            (args.email.strip().lower(),),
        )
    finally:
        conn.close()
    if not rows:
        return {"error": "No account was found with that email address."}
    cust = rows[0]
    current = session.get("customer_id")
    if current and current != cust["id"]:
        raise GuardrailError(
            "This session is already verified for a different account. "
            "Start a new session to switch accounts."
        )
    session["customer_id"] = cust["id"]
    session["customer_name"] = cust["name"]
    return {
        "verified": True,
        "name": cust["name"],
        "note": "Customer verified. Continue their original request. If they asked about an order without giving an ID, call list_my_orders.",
    }


def get_order_status(session, args):
    conn = get_conn()
    try:
        order = get_owned_order(conn, session, args.order_id)
        return {
            "order_id": order["id"],
            "item": order["item"],
            "amount": order["amount"],
            "status": order["status"],
            "order_date": order["order_date"],
            "delivered_date": order["delivered_date"],
            "latest_shipment_update": _latest_event(conn, order["id"]),
            "refund": _refund_for(conn, order["id"]),
        }
    finally:
        conn.close()


def get_tracking(session, args):
    conn = get_conn()
    try:
        order = get_owned_order(conn, session, args.order_id)
        events = _rows(
            conn,
            "SELECT stage, location, event_date FROM shipment_events "
            "WHERE order_id = ? ORDER BY event_date, id",
            (order["id"],),
        )
        return {
            "order_id": order["id"],
            "item": order["item"],
            "status": order["status"],
            "current": events[-1] if events else None,
            "history": events,
        }
    finally:
        conn.close()


def list_my_orders(session, args):
    cid = require_verified(session)
    conn = get_conn()
    try:
        orders = _rows(
            conn,
            "SELECT id, item, amount, status, order_date, delivered_date "
            "FROM orders WHERE customer_id = ? ORDER BY id DESC",
            (cid,),
        )
        for o in orders:
            o["latest_shipment_update"] = _latest_event(conn, o["id"])
        return {"count": len(orders), "orders": orders}
    finally:
        conn.close()


def request_refund(session, args):
    conn = get_conn()
    try:
        order = get_owned_order(conn, session, args.order_id)

        existing = _refund_for(conn, order["id"])
        if existing:
            raise GuardrailError(
                f"A refund already exists for this order (status: {existing['status']}). "
                "Only one refund is allowed per order."
            )
        if order["status"] != "delivered":
            raise GuardrailError(
                f"Order is {order['status']}. Only delivered orders can be refunded."
            )
        if not order["delivered_date"]:
            raise GuardrailError("This order has no delivery date on record.")

        days = (date.today() - date.fromisoformat(order["delivered_date"][:10])).days
        if days > REFUND_WINDOW_DAYS:
            raise GuardrailError(
                f"Delivered {days} days ago, which is outside the "
                f"{REFUND_WINDOW_DAYS}-day refund window."
            )

        needs_human = order["amount"] > REFUND_AUTO_LIMIT
        status = "pending_approval" if needs_human else "approved"
        cur = conn.execute(
            "INSERT INTO refunds (order_id, amount, reason, status, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (order["id"], order["amount"], args.reason, status, date.today().isoformat()),
        )
        if not needs_human:
            conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order["id"],))
        conn.commit()
        return {
            "refund_id": cur.lastrowid,
            "order_id": order["id"],
            "amount": order["amount"],
            "status": status,
            "message": (
                "Refund submitted and is pending approval by a human agent."
                if needs_human
                else "Refund approved."
            ),
        }
    finally:
        conn.close()


def cancel_order(session, args):
    conn = get_conn()
    try:
        order = get_owned_order(conn, session, args.order_id)
        if order["status"] != "processing":
            raise GuardrailError(
                f"Order is {order['status']}. Only orders that are still processing can be cancelled."
            )
        conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (order["id"],))
        conn.execute(
            "INSERT INTO shipment_events (order_id, stage, location, event_date) VALUES (?, ?, ?, ?)",
            (order["id"], "Cancelled", "Warehouse", date.today().isoformat()),
        )
        conn.commit()
        return {"order_id": order["id"], "status": "cancelled"}
    finally:
        conn.close()


def escalate_to_human(session, args):
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO tickets (customer_id, summary, priority, status, created_at) "
            "VALUES (?, ?, ?, 'open', ?)",
            (session.get("customer_id") or 0, args.summary, args.priority, date.today().isoformat()),
        )
        conn.commit()
        return {"ticket_id": cur.lastrowid, "status": "open"}
    finally:
        conn.close()


def search_policy(session, args):
    return {"policy": rag.search(args.query)}


TOOL_REGISTRY = {
    "verify_customer": (VerifyArgs, verify_customer),
    "get_order_status": (OrderArgs, get_order_status),
    "get_tracking": (OrderArgs, get_tracking),
    "list_my_orders": (NoArgs, list_my_orders),
    "request_refund": (RefundArgs, request_refund),
    "cancel_order": (OrderArgs, cancel_order),
    "escalate_to_human": (EscalateArgs, escalate_to_human),
    "search_policy": (SearchArgs, search_policy),
}

TOOL_DESCRIPTIONS = {
    "verify_customer": "Verify the customer by their account email address. Call this as soon as the customer gives an email.",
    "get_order_status": "Get status, dates, latest shipment update (stage and city) and any refund for ONE order by order ID.",
    "get_tracking": "Get the full shipment tracking history (stage and city for each step) for ONE order by order ID.",
    "list_my_orders": "List all orders of the verified customer with status and latest shipment update. Use when the customer does not give an order ID.",
    "request_refund": "Request a refund for a delivered order. Only call after the customer confirms.",
    "cancel_order": "Cancel an order that is still processing. Only call after the customer confirms.",
    "escalate_to_human": "Create a support ticket for a human agent when the request cannot be handled, the customer is upset, or you are unsure.",
    "search_policy": "Search store policies and general store information: products sold and prices, shipping, returns, refunds, warranty, payments, promotions, contact info and hours. Always call this for general questions.",
}

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": TOOL_DESCRIPTIONS[name],
            "parameters": model.model_json_schema(),
        },
    }
    for name, (model, _fn) in TOOL_REGISTRY.items()
]


def dispatch(name, args, session):
    if name not in TOOL_REGISTRY:
        return {"error": f"Unknown tool: {name}"}
    model, fn = TOOL_REGISTRY[name]
    try:
        parsed = model(**(args or {}))
    except ValidationError as e:
        return {"error": f"Invalid arguments for {name}: {e.errors()[0]['msg']}"}
    try:
        if name in TOOLS_NEEDING_VERIFICATION:
            require_verified(session)
        return fn(session, parsed)
    except GuardrailError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Internal error in {name}: {e}"}
