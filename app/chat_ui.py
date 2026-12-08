import html
import re

CSS = """
<style>
.stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {background:#eceff1 !important;}
[data-testid="stBottom"], [data-testid="stBottom"] > div {background:#eceff1 !important;}
[data-testid="stSidebar"] {background:#e2e6ea !important;}
#MainMenu, footer {visibility:hidden;}

.stApp h1, .stApp h2, .stApp h3, .stApp h4 {color:#374151 !important;font-weight:700 !important;}
.stApp p, .stApp label, .stApp li, .stApp small,
.stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stWidgetLabel"] p
{color:#4b5563 !important;font-weight:600 !important;}

.stApp input, .stApp textarea {color:#374151 !important;font-weight:600 !important;background:#ffffff !important;}
[data-baseweb="input"], [data-baseweb="base-input"], [data-baseweb="textarea"],
[data-baseweb="select"] > div {background:#ffffff !important;border-color:#cbd5e1 !important;}
.stApp [data-baseweb="select"] span, .stApp [data-baseweb="select"] div {color:#374151 !important;}
[data-baseweb="popover"] li, [data-baseweb="menu"] {background:#ffffff !important;color:#374151 !important;}
[data-testid="stChatInput"], [data-testid="stChatInput"] > div {background:#ffffff !important;}

.stApp button[kind="secondary"], .stApp [data-testid="stBaseButton-secondary"],
.stApp [data-testid="stBaseButton-secondaryFormSubmit"] {background:#ffffff !important;border:1px solid #cbd5e1 !important;}
.stApp button[kind="primary"], .stApp [data-testid="stBaseButton-primary"],
.stApp [data-testid="stBaseButton-primaryFormSubmit"] {background:#0084ff !important;border:none !important;}
.stApp button[kind="primary"] p, .stApp [data-testid="stBaseButton-primary"] p,
.stApp [data-testid="stBaseButton-primaryFormSubmit"] p {color:#ffffff !important;}

[data-testid="stExpander"] {background:#ffffff !important;border:1px solid #e5e7eb !important;border-radius:10px;}
[data-testid="stExpander"] summary p {color:#374151 !important;}
[data-testid="stVerticalBlockBorderWrapper"] {background:#ffffff;border-radius:12px;}

.row {display:flex;align-items:flex-end;gap:8px;margin:8px 0;}
.row.right {justify-content:flex-end;}
.row.left {justify-content:flex-start;}
.av {width:30px;height:30px;border-radius:50%;color:#fff;font-size:12px;font-weight:700;
     display:flex;align-items:center;justify-content:center;flex-shrink:0;}
.bubble {max-width:420px;padding:9px 14px;border-radius:18px;font-size:15px;line-height:1.4;font-weight:500;}
.bubble.blue {background:#0084ff;color:#ffffff;border-bottom-right-radius:4px;}
.bubble.gray {background:#e5e7eb;color:#374151;border-bottom-left-radius:4px;}
.bubble.green {background:#dcf8c6;color:#374151;border-bottom-left-radius:4px;}
.who {font-size:11px;color:#6b7280;font-weight:600;margin:0 0 2px 4px;}
.sys {display:table;margin:12px auto;padding:4px 14px;border-radius:999px;
      background:#e8f5e9;color:#166534;font-size:12px;font-weight:600;}
.dot {display:inline-block;width:8px;height:8px;border-radius:50%;background:#22c55e;margin-right:6px;}
.banner {border-radius:10px;padding:8px 14px;font-size:14px;font-weight:600;margin-bottom:8px;}
.banner.live {background:#dcfce7;color:#166534;}
.banner.wait {background:#fef3c7;color:#92400e;}
</style>
"""

BLUE = "#0084ff"
GRAY = "#6b7280"
GREEN = "#16a34a"


def fmt(text):
    safe = html.escape(text or "").replace("\n", "<br>")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)


def avatar(letters, color):
    return f'<div class="av" style="background:{color}">{html.escape(letters)}</div>'


def row(side, av, text, cls, label=None):
    body = f'<div class="bubble {cls}">{text}</div>'
    if label:
        body = f'<div><div class="who">{label}</div>{body}</div>'
    inner = body + av if side == "right" else av + body
    return f'<div class="row {side}">{inner}</div>'


def message_html(m, first, viewer="customer"):
    role = m["role"]
    text = fmt(m["content"])
    if role == "system":
        return f'<div class="sys"><span class="dot"></span>{text}</div>'
    if role == "user":
        av = avatar(first[:1].upper(), BLUE)
        if viewer == "customer":
            return row("right", av, text, "blue")
        return row("left", av, text, "gray")
    if role == "human":
        name = m.get("name") or "Agent"
        av = avatar(name[:1].upper(), GREEN)
        if viewer == "customer":
            return row("left", av, text, "green", label=f"{html.escape(name)} &middot; Support agent")
        return row("right", av, text, "green")
    return row("left", avatar("AI", GRAY), text, "gray")


def banner_html(state):
    if state["status"] == "human":
        name = html.escape(state.get("agent_name") or "A support agent")
        return (f'<div class="banner live"><span class="dot"></span>'
                f'<b>{name}</b> from support is handling your chat</div>')
    if state["status"] == "waiting":
        return '<div class="banner wait">Waiting for a human agent to join...</div>'
    return ""
