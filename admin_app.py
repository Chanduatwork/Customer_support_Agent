import streamlit as st
import streamlit.components.v1 as components

from app import chat_store
from app.chat_ui import CSS as CHAT_CSS, message_html
from app.db import get_conn

st.set_page_config(page_title="Support Console", layout="wide")

EXTRA_CSS = """
<style>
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
</style>
"""
st.markdown(CHAT_CSS + EXTRA_CSS, unsafe_allow_html=True)
chat_store.init()


def q(sql, params=()):
    conn = get_conn()
    try:
        cur = conn.execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()


def run(sql, params=()):
    conn = get_conn()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


with st.sidebar:
    st.header("Support console")
    agent_name = st.text_input("Your name", "Maria Chen")
    st.caption("Demo console without a login. Do not expose it publicly.")

STATUS_LABEL = {"waiting": "WAITING", "human": "with agent", "ai": "AI"}


@st.fragment(run_every=3)
def live_chat(cid, agent_name):
    state = chat_store.get_state(cid)
    first = q("SELECT name FROM customers WHERE id = ?", (cid,))[0]["name"].split()[0]
    msgs = chat_store.get_messages(cid)

    if state["status"] == "waiting":
        st.warning("This customer is waiting for a human agent.")

    box = st.container(height=400, border=True)
    with box:
        html_body = "".join(message_html(m, first, "admin") for m in msgs)
        st.markdown(html_body + '<div id="chat-end"></div>', unsafe_allow_html=True)

    marker = f"{cid}:{len(msgs)}"
    if marker != st.session_state.get("seen_marker"):
        st.session_state.seen_marker = marker
        components.html(
            "<script>const el = window.parent.document.getElementById('chat-end');"
            "if (el) { el.scrollIntoView({behavior: 'smooth', block: 'end'}); }</script>",
            height=0,
        )

    if state["status"] != "human":
        if st.button(f"Join chat as {agent_name}", type="primary", key=f"join_{cid}"):
            chat_store.set_state(cid, "human", agent_name)
            chat_store.add_message(cid, "system", None, f"{agent_name} joined the chat")
            st.rerun()
    else:
        st.success(f"{state['agent_name']} is handling this chat.")
        if st.button("Leave chat and hand back to the assistant", key=f"leave_{cid}"):
            chat_store.set_state(cid, "ai", None)
            chat_store.add_message(cid, "system", None,
                                   f"{state['agent_name']} left the chat. You are back with the assistant.")
            st.rerun()


section = st.radio(
    "Section",
    ["Live chats", "Tickets", "Pending refunds"],
    horizontal=True,
    label_visibility="collapsed",
)

picked = None

if section == "Live chats":
    chats = chat_store.active_chats()
    if not chats:
        st.info("No conversations yet.")
    else:
        labels = {
            c["id"]: f"{c['name']}  [{STATUS_LABEL.get(c['status'], c['status'])}]" for c in chats
        }
        picked = st.selectbox("Conversation", [c["id"] for c in chats], format_func=lambda i: labels[i])
        live_chat(picked, agent_name)

elif section == "Tickets":
    tickets = q(
        "SELECT t.id, c.name AS customer, t.summary, t.priority, t.status, t.created_at "
        "FROM tickets t LEFT JOIN customers c ON c.id = t.customer_id "
        "ORDER BY (t.status = 'open') DESC, t.id DESC"
    )
    if not tickets:
        st.info("No tickets.")
    else:
        st.dataframe(tickets, use_container_width=True, hide_index=True)
        open_ids = [t["id"] for t in tickets if t["status"] == "open"]
        if open_ids:
            tid = st.selectbox("Open ticket", open_ids)
            if st.button("Mark resolved"):
                run("UPDATE tickets SET status = 'resolved' WHERE id = ?", (tid,))
                st.rerun()

else:
    pending = q(
        "SELECT r.id, r.order_id, o.item, r.amount, r.reason, c.id AS cid, c.name AS customer "
        "FROM refunds r JOIN orders o ON o.id = r.order_id JOIN customers c ON c.id = o.customer_id "
        "WHERE r.status = 'pending_approval' ORDER BY r.id"
    )
    if not pending:
        st.info("No refunds waiting for approval.")
    for r in pending:
        with st.container(border=True):
            st.markdown(
                f"**{r['customer']}** - order #{r['order_id']} ({r['item']}) - "
                f"**${r['amount']:.2f}**  \nReason: {r['reason']}"
            )
            a, b, _ = st.columns([1, 1, 6])
            if a.button("Approve", key=f"ap_{r['id']}"):
                run("UPDATE refunds SET status = 'approved' WHERE id = ?", (r["id"],))
                run("UPDATE orders SET status = 'refunded' WHERE id = ?", (r["order_id"],))
                chat_store.add_message(r["cid"], "system", None,
                                       f"Your refund of ${r['amount']:.2f} for order #{r['order_id']} was approved.")
                st.rerun()
            if b.button("Reject", key=f"rj_{r['id']}"):
                run("UPDATE refunds SET status = 'rejected' WHERE id = ?", (r["id"],))
                chat_store.add_message(r["cid"], "system", None,
                                       f"Your refund request for order #{r['order_id']} was not approved.")
                st.rerun()

if section == "Live chats":
    state = chat_store.get_state(picked) if picked else None
    can_reply = bool(state and state["status"] == "human")
    text = st.chat_input(
        "Reply to the customer..." if can_reply else "Join the chat to reply",
        disabled=not can_reply,
    )
    if text and text.strip() and can_reply:
        chat_store.add_message(picked, "human", state["agent_name"], text.strip())
        st.rerun()

