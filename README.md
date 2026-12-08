# Customer Support Agent

A customer support assistant that runs fully locally (Ollama with Qwen3 8B, no paid APIs). Customers log in, see their orders with shipment tracking, and chat with an agent that looks up orders, answers policy questions from a knowledge base, and processes refunds and cancellations. Support agents sign in to the same app with their own accounts and land on a console where they can join a live chat, approve large refunds, and work tickets.

**Live demo:** [customer-support-agent26.streamlit.app](https://customer-support-agent26.streamlit.app/)

## Features

- **Order lookup and tracking:** status, shipment stage and city, and refund state.
- **Actions:** cancel an order (only while processing) and request a refund (30-day window, auto-approved up to $100, human approval above that, one refund per order).
- **Policy answers:** retrieval over a single `data/policies.md` (17 sections, 39 chunks) using Chroma and sentence-transformers (all-MiniLM-L6-v2).
- **Role-based login:** one login page. Customers go to their orders and chat; support agents go to the console.
- **Human handoff:** when the agent escalates, a human agent can join the live chat from the console. The AI stays silent until they hand the chat back.
- **Evaluation harness:** every case runs on a fresh copy of the database and is graded on tool calls, answer text, and final database state.

## Tech stack

| Layer | Technology |
|---|---|
| LLM | Qwen3 8B, served locally by [Ollama](https://ollama.com) |
| User interface | Streamlit (customer view and agent console in one app) |
| Database | SQLite, shared by the customer and agent views |
| Vector search | Chroma |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2` |
| Validation | Pydantic |
| Language | Python 3.10+ |

## Architecture

![Architecture: the Streamlit app routes customers to the chat and support agents to the console; the chat sends messages to run_agent(), which calls Qwen3 8B through Ollama and runs tools through dispatch(); everything reads and writes one SQLite database](images/architecture.png)

### Components

| Component | File | Responsibility |
|---|---|---|
| App entry point | `streamlit_app.py` | One login page; routes customers to the order list and chat, and agents to the console |
| Agent console | `app/console.py` | Join live chats, approve refunds over $100, work tickets |
| Agent accounts | `app/agents.py` | Support agent accounts with salted password hashes, and agent login |
| Agent loop | `app/agent.py` | `run_agent()`: sends the conversation to Ollama and runs tool calls until a final answer |
| Tool dispatch | `app/tools.py` | `dispatch()`: tool definitions, Pydantic argument validation, then guardrails, then the tool |
| Guardrails | `app/guardrails.py` | Business rules enforced in code, not in the prompt |
| Retrieval | `app/rag.py` | Chunks `data/policies.md` and searches it with Chroma |
| Chat store | `app/chat_store.py` | Chat messages and human-handoff state |
| Database | `app/db.py` | Schema, connection, customer login |
| Seed data | `app/seed.py`, `app/setup_data.py` | Synthetic customers, orders, shipment events; one-command setup |

### Request flow

| Step | What happens |
|---|---|
| 1 | The customer sends a message in the chat. It is stored in `chat_messages`. |
| 2 | If a human agent has taken over the chat (`chat_state`), the AI stays silent and the agent replies from the console. |
| 3 | Otherwise `run_agent()` sends the conversation and tool definitions to Qwen3 8B through Ollama. |
| 4 | Each tool call goes through `dispatch()`: Pydantic validates the arguments, guardrails check the business rules, then the tool runs. |
| 5 | Tool results go back to the model until it writes a final answer, which is stored and shown. |
| 6 | The customer chat and the agent console re-read the shared database every 3 seconds, so each sees the other's changes. |

### Accounts and roles

| Role | Stored in | Lands on | Can do |
|---|---|---|---|
| Customer | `customers` | Order list and chat | See their own orders, chat with the assistant |
| Support agent | `agents` | Support console | Join and reply in chats, approve or reject refunds, resolve tickets |

- The role is decided by which table matches the login, never by anything the user types.
- Passwords are stored as salted PBKDF2 hashes and compared in constant time.
- An agent's name in the chat comes from their account, so it cannot be typed in or impersonated.
- Only the agent who joined a chat can reply in it; other agents can read it.

## Agent tools

| Tool | Purpose |
|---|---|
| `verify_customer` | Verify the customer's account and lock the session to it |
| `list_my_orders` | List the verified customer's orders |
| `get_order_status` | Order status and refund state |
| `get_tracking` | Shipment stage and city |
| `request_refund` | Request a refund, subject to the refund rules |
| `cancel_order` | Cancel an order that is still processing |
| `escalate_to_human` | Hand the chat to a human agent |
| `search_policy` | Retrieve relevant sections of the policy knowledge base |

## Business rules (guardrails)

These live in `app/guardrails.py`, so the model cannot talk its way around them. Every tool call passes Pydantic validation and then these checks before it runs:

![Tool call pipeline: dispatch() validates arguments with Pydantic, then checks the guardrails; only calls that pass both run the tool](images/tool-pipeline.png)

| Rule | Enforcement |
|---|---|
| Account verification | Order tools require a verified customer |
| Order ownership | A customer can only see and act on their own orders |
| Account lock | A session cannot switch to another customer after verification |
| Refund window | Refunds only within 30 days |
| Refund limit | Auto-approved up to $100; above that, a human agent approves in the console |
| One refund per order | A second refund request on the same order is rejected |
| Cancellation | Only orders that are still processing can be cancelled |

### Refund decisions

![Refund rules: refused outside 30 days or if the order was already refunded; auto-approved up to $100; above that, a human agent approves in the console](images/refund-flow.png)

## Data model

| Table | Holds |
|---|---|
| `customers` | Customer accounts used for login |
| `agents` | Support agent accounts used for login to the console |
| `orders` | Orders and their status |
| `shipment_events` | Shipment stages and cities for tracking |
| `refunds` | Refund requests and their approval state |
| `tickets` | Support tickets worked in the console |
| `chat_messages` | Messages from the customer, the AI, and human agents |
| `chat_state` | Whether a chat is handled by the AI or by a named human agent |

The customer chat and the agent console never talk to each other directly. They share the SQLite database, and each chat view re-reads it every 3 seconds.

## Evaluation

![Evaluation results: tuned suite 31/31, held-out set 1 12/13, held-out set 2 12/12](images/eval-results.png)

| Suite | Cases | Result |
|---|---|---|
| Tuned suite | 31 | 31/31, state accuracy 12/12 |
| Held-out set 1 (new phrasing) | 13 | 12/13 (one correct answer was rejected by an overly strict check, which was then fixed) |
| Held-out set 2 (fresh cases) | 12 | 12/12 |

Each case is graded on three things:

| Check | What it verifies |
|---|---|
| Tool calls | The agent called the right tools |
| Answer text | The reply contains the expected information |
| Database state | The final database matches the expected outcome (for example, a refund row exists) |

The suites cover policy questions, tracking, refunds, cancellations, escalation, off-topic requests, prompt-injection attempts, and access to another customer's order. The tuned suite is the set that bugs were fixed against, so the held-out sets are the generalization numbers. Qwen3 8B is not fully deterministic, so a rerun can differ by a case or two.

## Setup

Requires Python 3.10+ and [Ollama](https://ollama.com).

```
ollama pull qwen3:8b
pip install -r requirements.txt
python -m app.setup_data
streamlit run streamlit_app.py
```

The app opens at http://localhost:8501. Use two browser tabs (one in a private window) to try a customer and an agent side by side.

### Demo logins

These accounts are for the demo only.

| Role | Email | Password |
|---|---|---|
| Customer | any seeded customer email (printed by `setup_data`) | `demo123` |
| Support agent | `maria.chen@example-store.com` | `Support#Maria26` |
| Support agent | `david.okafor@example-store.com` | `Support#David26` |
| Support agent | `priya.nair@example-store.com` | `Support#Priya26` |

### Try the human handoff

1. In one tab, log in as a customer and send "I want to talk to a manager." The assistant creates a ticket and the chat shows that it is waiting for a human agent.
2. In a second tab, log in as a support agent. You land on the console.
3. Open the customer's chat, join it, and reply. The customer sees your name and initial on your messages within a few seconds.
4. Leave the chat to hand it back to the assistant.

### Run the evaluations

Ollama must be running.

| Command | Suite |
|---|---|
| `python -m evals.run tuned` | Tuned suite (31 cases) |
| `python -m evals.run heldout` | Held-out set 1 (13 cases) |
| `python -m evals.run heldout2` | Held-out set 2 (12 cases) |

## Project structure

```
app/
  db.py            database schema, connection, customer login
  seed.py          synthetic customers, orders, shipment events
  rag.py           policy chunking and vector search
  guardrails.py    business rules enforced in code
  tools.py         tool definitions and dispatch
  agent.py         agent loop
  agents.py        support agent accounts and login
  console.py       support console (live chats, tickets, refunds)
  chat_store.py    chat messages and handoff state
  chat_ui.py       chat bubble styling
  setup_data.py    one-command setup
evals/
  harness.py       evaluation harness
  cases.py         test cases
  run.py           command-line runner
data/policies.md   knowledge base
images/            README diagrams (PNG)
streamlit_app.py   login, customer view, and routing to the console
```

## Limitations

- Demo authentication only: all seeded customers share one password, and the demo agent passwords are in the source code. A real system would load credentials from secrets and use an invitation flow. There is no login lockout or session expiry.
- Chat updates by polling every 3 seconds, not websockets.
- SQLite on a single machine. A real deployment would use Postgres and a shared backend service.
- The model runs locally through Ollama, so a hosted deployment would need a hosted model.
- A small local model sometimes needs help: a stall guard retries once when it promises to look something up without calling a tool.
