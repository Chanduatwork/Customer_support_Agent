
REFUND_AUTO_LIMIT = 100.00   
REFUND_WINDOW_DAYS = 30     

TOOLS_NEEDING_VERIFICATION = {
    "get_order_status",
    "get_tracking",
    "list_my_orders",
    "request_refund",
    "cancel_order",
}


class GuardrailError(Exception):
    pass


def require_verified(session):
    cid = session.get("customer_id")
    if not cid:
        raise GuardrailError(
            "Customer is not verified. Ask for their account email and call verify_customer first."
        )
    return cid


def get_owned_order(conn, session, order_id):
    cid = require_verified(session)
    cur = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    row = cur.fetchone()
    if row is None:
        raise GuardrailError(f"Order {order_id} was not found on this account.")
    order = dict(zip([c[0] for c in cur.description], row))
    if order["customer_id"] != cid:
        raise GuardrailError(f"Order {order_id} was not found on this account.")
    return order
