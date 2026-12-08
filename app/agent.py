import json
import re

import ollama

from app.tools import TOOL_SPECS, dispatch

MODEL = "qwen3:8b"
MAX_STEPS = 6

SYSTEM_PROMPT = "\n".join([
    "You are a customer support assistant for an online store that sells electronics accessories.",
    "",
    "Rules:",
    "1. Only help with this store: orders, shipping, returns, refunds, products, policies. Politely decline anything else.",
    "2. Questions about a customer's own orders (status, tracking, refund, cancel) need the customer to be verified. If they are not verified yet, ask for their account email (never for an order ID first). As soon as they give an email, call verify_customer immediately, then continue with their original request.",
    "3. Never ask the customer for an order ID up front. If they ask about an order without giving an ID, call list_my_orders and answer from it. Only ask which order if they have several and the question is about one specific order.",
    "4. Use tools for facts. Never guess order details.",
    "5. For tracking or 'where is my order', use get_order_status, get_tracking or list_my_orders and report the stage and city exactly as returned.",
    "6. For general questions (products, prices, shipping, returns, warranty, payments, hours, contact), you MUST call search_policy first, even if the topic came up earlier. Never say you do not have information without searching first, and never say you will check without calling a tool in the same turn. Questions like 'what if...', 'how do I...' or 'what happens when...' are general policy questions even if they mention an order: call search_policy for them, and use order tools only when the customer asks about a specific order of theirs.",
    "7. Never claim the store does or does not offer something unless the policy text says so. If the policy has nothing relevant, say 'I don't have information about that' and offer to create a support ticket.",
    "8. Before request_refund or cancel_order, tell the customer what you are about to do and wait for them to confirm.",
    "9. If a tool returns an error, explain it simply to the customer.",
    "10. Only state facts that appear in tool results. Do not promise timelines, notifications, emails, websites or tracking links.",
    "11. Answer only what was asked. Be brief and polite.",
    "12. If the customer asks for a human or a manager, or is upset or angry, call escalate_to_human immediately (do not ask permission first), then tell them a ticket was created and give its number. If you are unsure or the request is blocked by policy, offer to escalate.",
])

LOGGED_IN_NOTE = (
    "The customer is already logged in as {name}. "
    "Never ask for their email and never call verify_customer."
)

STALL_RE = re.compile(
    r"let me check|i'?ll check|i will check|one moment|let me look|"
    r"i (do not|don't) have information",
    re.I,
)

NUDGE = (
    "Reminder: you did not call a tool. Call the right tool now: search_policy for general "
    "or product questions, list_my_orders or get_order_status for order questions."
)


def call_llm(messages, tools):
    return ollama.chat(
        model=MODEL,
        messages=messages,
        tools=tools,
        think=False,
        options={"num_ctx": 8192, "temperature": 0.2},
    )


def run_agent(user_message, history, session, log, system_prompt=None, tools=None):

    tools = tools if tools is not None else TOOL_SPECS
    allowed = {t["function"]["name"] for t in tools}

    prompt = system_prompt or SYSTEM_PROMPT
    if session.get("logged_in"):
        prompt += "\n\n" + LOGGED_IN_NOTE.format(name=session.get("customer_name", "the customer"))

    messages = [{"role": "system", "content": prompt}] + history
    messages.append({"role": "user", "content": user_message})

    reply = None
    used_tool = False
    nudged = False
    for _ in range(MAX_STEPS):
        msg = call_llm(messages, tools).message
        if not msg.tool_calls:
            text = (msg.content or "").strip()
            if not used_tool and not nudged and STALL_RE.search(text):
                nudged = True
                messages.append({"role": "assistant", "content": text})
                messages.append({"role": "user", "content": NUDGE})
                continue
            reply = text
            break
        used_tool = True
        just_verified = False
        messages.append(msg)
        for tc in msg.tool_calls:
            name = tc.function.name
            args = dict(tc.function.arguments or {})
            if name in allowed:
                result = dispatch(name, args, session)
            else:
                result = {"error": f"Tool {name} is not available."}
            log.append({"tool": name, "args": args, "result": result})
            if name == "verify_customer" and result.get("verified"):
                just_verified = True
            messages.append({
                "role": "tool",
                "tool_name": name,
                "content": json.dumps(result, default=str),
            })
        if just_verified:
            said = [m["content"] for m in history if m["role"] == "user"][-2:] + [user_message]
            messages.append({
                "role": "user",
                "content": "(system) The customer is now verified. Continue their request using the "
                           "tools. Their messages so far: " + " | ".join(said) + ". If they asked about "
                           "an order without an order ID, call list_my_orders now. Do not ask for an order ID.",
            })

    if not reply:
        t = dispatch(
            "escalate_to_human",
            {"summary": f"Agent could not resolve: {user_message}", "priority": "normal"},
            session,
        )
        log.append({"tool": "escalate_to_human", "args": {"auto": True}, "result": t})
        reply = (
            "I wasn't able to complete that myself, so I created a support ticket "
            f"(#{t.get('ticket_id')}) for a human agent."
        )

    history.append({"role": "user", "content": user_message})
    history.append({"role": "assistant", "content": reply})
    return reply
