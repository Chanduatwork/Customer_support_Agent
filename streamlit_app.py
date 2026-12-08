import html
from collections import defaultdict

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="Customer Support", layout="wide")

from app import agents, chat_store, rag
from app.agent import run_agent
from app.chat_ui import CSS as CHAT_CSS, banner_html, message_html, row, avatar, GRAY
from app.console import console_page
from app.db import DB_PATH, get_conn, login
from app.tools import TOOL_SPECS

CHAT_TOOLS = [t for t in TOOL_SPECS if t["function"]["name"] != "verify_customer"]

STEPS = ["Order placed", "Packing", "Shipped", "In transit", "Out for delivery", "Delivered"]
BADGES = {
    "processing": ("#b45309", "#fef3c7"),
    "shipped": ("#1d4ed8", "#dbeafe"),
    "delivered": ("#15803d", "#dcfce7"),
    "cancelled": ("#4b5563", "#f3f4f6"),
    "refunded": ("#6d28d9", "#ede9fe"),
}
REFUND_LABELS = {
    "approved": "Refund approved",
    "pending_approval": "Refund pending approval",
    "rejected": "Refund declined",
}

EXTRA_CSS = """
<style>
.card {background:#fff;border-radius:14px;padding:16px 18px;box-shadow:0 1px 4px rgba(0,0,0,.08);
       margin-bottom:6px;color:#1c1e21;min-height:190px;}
.card .item {font-size:17px;font-weight:600;margin-bottom:2px;}
.card .meta {color:#6b7280;font-size:13px;margin-bottom:10px;}
.card .price {font-size:16px;font-weight:600;margin:6px 0 10px 0;}
.badge {display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;margin-right:6px;}
.bar {background:#e5e7eb;border-radius:999px;height:6px;margin:10px 0 6px 0;overflow:hidden;}
.fill {background:#0084ff;height:6px;border-radius:999px;}
.where {font-size:13px;color:#374151;}
.muted {font-size:13px;color:#6b7280;margin-top:10px;}

.stApp input, .stApp textarea, [data-testid="stChatInput"] textarea {caret-color:#0084ff !important;}
[data-baseweb="input"] {border-radius:10px !important;}

[data-testid="stChatInput"] {
  border:1px solid #cbd5e1 !important;border-radius:26px !important;background:#ffffff !important;
  box-shadow:0 2px 8px rgba(0,0,0,.06);padding:2px 6px;
}
[data-testid="stChatInput"]:focus-within {
  border-color:#0084ff !important;box-shadow:0 0 0 3px rgba(0,132,255,.18);
}
[data-testid="stChatInput"] > div,
[data-testid="stChatInput"] [data-baseweb="textarea"],
[data-testid="stChatInput"] [data-baseweb="base-input"] {
  border:none !important;box-shadow:none !important;background:transparent !important;
}
[data-testid="stChatInput"] textarea {font-size:15px !important;padding:12px 8px !important;outline:none !important;}
[data-testid="stChatInput"] textarea::placeholder {color:#9ca3af !important;font-weight:500 !important;}
[data-testid="stChatInputSubmitButton"] {background:#0084ff !important;color:#ffffff !important;border-radius:50% !important;}
[data-testid="stChatInputSubmitButton"]:disabled {background:#cbd5e1 !important;}
[data-testid="stChatInputSubmitButton"] svg {fill:#ffffff !important;color:#ffffff !important;}

[data-stale="true"] {opacity:1 !important;transition:none !important;}
[data-testid="stStatusWidget"] {visibility:hidden;}

.typing {display:inline-flex;gap:4px;align-items:center;height:14px;}
.typing span {width:7px;height:7px;border-radius:50%;background:#9ca3af;animation:blink 1.2s infinite;}
.typing span:nth-child(2) {animation-delay:.2s;}
.typing span:nth-child(3) {animation-delay:.4s;}
@keyframes blink {0%,80%,100% {opacity:.25;} 40% {opacity:1;}}
</style>
"""
st.markdown(CHAT_CSS + EXTRA_CSS, unsafe_allow_html=True)

TYPING_BUBBLE = row(
    "left", avatar("AI", GRAY), '<span class="typing"><span></span><span></span><span></span></span>', "gray"
)


def q(sql, params=()):
    conn = get_conn()
    try:
        cur = conn.execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()


@st.cache_resource
def warm_up():
    try:
        rag.get_collection()
    except Exception:
        rag.build_index()
    chat_store.init()
    agents.init()
    return True


def logout():
    for k in ["user", "agent", "session", "seen_count", "seen_marker", "show_all", "pending"]:
        st.session_state.pop(k, None)


def card_html(o):
    fg, bg = BADGES.get(o["status"], ("#374151", "#f3f4f6"))
    badges = f'<span class="badge" style="color:{fg};background:{bg}">{o["status"].capitalize()}</span>'
    if o["refund"]:
        label = REFUND_LABELS.get(o["refund"], "Refund")
        badges += f'<span class="badge" style="color:#6d28d9;background:#ede9fe">{label}</span>'

    if o["status"] == "cancelled":
        track = '<div class="muted">This order was cancelled.</div>'
    else:
        idx = STEPS.index(o["stage"]) if o["stage"] in STEPS else 0
        pct = int((idx + 1) / len(STEPS) * 100)
        where = html.escape(f"{o['stage']} - {o['location']}") if o["stage"] else ""
        track = (f'<div class="bar"><div class="fill" style="width:{pct}%"></div></div>'
                 f'<div class="where">{where}</div>')

    if o["status"] in ("delivered", "refunded") and o["delivered_date"]:
        dates = f"Delivered {o['delivered_date']}"
    else:
        dates = f"Ordered {o['order_date']}"

    return (
        f'<div class="card">'
        f'<div class="item">{html.escape(o["item"])}</div>'
        f'<div class="meta">Order #{o["order_id"]} &middot; {dates}</div>'
        f'{badges}'
        f'<div class="price">${o["amount"]:.2f}</div>'
        f'{track}'
        f'</div>'
    )


@st.fragment(run_every=3)
def chat_view(cid, first):
    state = chat_store.get_state(cid)
    msgs = chat_store.get_messages(cid)
    typing = bool(st.session_state.get("pending"))
    banner = banner_html(state)
    if banner:
        st.markdown(banner, unsafe_allow_html=True)
    box = st.container(height=420, border=True)
    with box:
        greeting = row(
            "left", avatar("AI", GRAY),
            f"Hi {html.escape(first)}! I can help with your orders, shipping, returns and refunds.",
            "gray",
        )
        parts = [greeting] + [message_html(m, first, "customer") for m in msgs]
        if typing:
            parts.append(TYPING_BUBBLE)
        st.markdown("".join(parts) + '<div id="chat-end"></div>', unsafe_allow_html=True)
    marker = len(msgs) + (1 if typing else 0)
    if marker != st.session_state.get("seen_count"):
        st.session_state.seen_count = marker
        components.html(
            "<script>const el = window.parent.document.getElementById('chat-end');"
            "if (el) { el.scrollIntoView({behavior: 'smooth', block: 'end'}); }</script>",
            height=0,
        )


if not DB_PATH.exists():
    st.error("Database not found. Run python -m app.setup_data first.")
    st.stop()
warm_up()

if not st.session_state.get("user") and not st.session_state.get("agent"):
    left, mid, right = st.columns([1, 1.2, 1])
    with mid:
        st.title("Customer Support")
        st.caption("Log in to continue.")
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            ok = st.form_submit_button("Log in")
        if ok:
            agent = agents.login_agent(email, password)
            if agent:
                st.session_state.agent = agent
                st.rerun()
            user = login(email.strip(), password)
            if user:
                st.session_state.user = user
                st.session_state.session = {
                    "customer_id": user["id"],
                    "customer_name": user["name"],
                    "logged_in": True,
                }
                st.rerun()
            else:
                st.error("Wrong email or password.")
        with st.expander("Demo customer accounts"):
            st.caption("Demo only. All demo customers use the password: demo123")
            for r in q("SELECT c.email FROM customers c LIMIT 3"):
                st.code(r["email"])
    st.stop()

if st.session_state.get("agent"):
    console_page(st.session_state.agent, logout)
    st.stop()

user = st.session_state.user
cid = user["id"]
first = user["name"].split()[0]

prompt = st.chat_input("Type a message...")
if prompt:
    state = chat_store.get_state(cid)
    history = chat_store.history_for_agent(cid)
    chat_store.add_message(cid, "user", user["name"], prompt)
    if state["status"] != "human":
        st.session_state.pending = {"text": prompt, "history": history}

top_l, top_r = st.columns([6, 1])
top_l.markdown(f"## Hi, {first}")
top_r.button("Log out", on_click=logout)

st.markdown("### My orders")
orders = q(
    "SELECT o.id AS order_id, o.item, o.amount, o.status, o.order_date, o.delivered_date, "
    "(SELECT stage FROM shipment_events WHERE order_id=o.id ORDER BY event_date DESC, id DESC LIMIT 1) AS stage, "
    "(SELECT location FROM shipment_events WHERE order_id=o.id ORDER BY event_date DESC, id DESC LIMIT 1) AS location, "
    "(SELECT status FROM refunds WHERE order_id=o.id LIMIT 1) AS refund "
    "FROM orders o WHERE o.customer_id = ? ORDER BY o.id DESC",
    (cid,),
)

if not orders:
    st.info("You have no orders yet.")
else:
    events = defaultdict(list)
    ids = [o["order_id"] for o in orders]
    marks = ",".join("?" * len(ids))
    for e in q(
        f"SELECT order_id, stage, location, event_date FROM shipment_events "
        f"WHERE order_id IN ({marks}) ORDER BY event_date, id",
        tuple(ids),
    ):
        events[e["order_id"]].append(e)

    show_all = st.checkbox(f"Show all {len(orders)} orders", key="show_all") if len(orders) > 6 else True
    visible = orders if show_all else orders[:6]

    for i in range(0, len(visible), 3):
        cols = st.columns(3)
        for col, o in zip(cols, visible[i:i + 3]):
            with col:
                st.markdown(card_html(o), unsafe_allow_html=True)
                with st.expander("Tracking history"):
                    for e in events[o["order_id"]]:
                        st.markdown(f"**{e['stage']}** - {e['location']}  \n{e['event_date']}")

st.markdown("### Chat with support")
chat_view(cid, first)

pending = st.session_state.get("pending")
if pending:
    st.session_state.pop("pending", None)
    log = []
    try:
        reply = run_agent(
            pending["text"], pending["history"], st.session_state.session, log, tools=CHAT_TOOLS
        )
    except Exception:
        reply = "Sorry, something went wrong on my side. Please try again."
    chat_store.add_message(cid, "assistant", "Assistant", reply)
    if any(l["tool"] == "escalate_to_human" and "ticket_id" in l["result"] for l in log):
        chat_store.set_state(cid, "waiting")
        chat_store.add_message(cid, "system", None,
                               "A support ticket was created. Waiting for a human agent to join.")
    st.rerun()
