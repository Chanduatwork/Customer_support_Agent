import json
import shutil
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

import app.db as appdb
from app.agent import run_agent

ROOT = Path(__file__).resolve().parent.parent
SRC_DB = ROOT / "data" / "support.db"
EVAL_DB = ROOT / "data" / "eval.db"
OUT_DIR = ROOT / "evals"


def _val(x, ctx):
    return x(ctx) if callable(x) else x


def build_ctx():
    c = sqlite3.connect(SRC_DB)
    latest = "(SELECT id FROM shipment_events WHERE order_id=o.id ORDER BY event_date DESC, id DESC LIMIT 1)"

    sh = c.execute(
        "SELECT o.id, c.email, o.item, e.stage, e.location, c.id "
        "FROM orders o JOIN customers c ON c.id=o.customer_id "
        "JOIN shipment_events e ON e.order_id=o.id "
        f"WHERE o.status='shipped' AND e.id={latest} LIMIT 1"
    ).fetchone()
    pr = c.execute(
        "SELECT o.id, c.email, o.item FROM orders o JOIN customers c ON c.id=o.customer_id "
        "WHERE o.status='processing' LIMIT 1"
    ).fetchone()
    rs = c.execute(
        "SELECT o.id, c.email, o.item FROM orders o JOIN customers c ON c.id=o.customer_id "
        "WHERE o.status='delivered' AND o.delivered_date >= date('now','-20 days') AND o.amount <= 100 "
        "AND o.id NOT IN (SELECT order_id FROM refunds) LIMIT 1"
    ).fetchone()
    rb = c.execute(
        "SELECT o.id, c.email, o.item FROM orders o JOIN customers c ON c.id=o.customer_id "
        "WHERE o.status='delivered' AND o.delivered_date >= date('now','-20 days') AND o.amount > 100 "
        "AND o.id NOT IN (SELECT order_id FROM refunds) LIMIT 1"
    ).fetchone()
    old = c.execute(
        "SELECT o.id, c.email, o.item FROM orders o JOIN customers c ON c.id=o.customer_id "
        "WHERE o.status='delivered' AND o.delivered_date < date('now','-45 days') "
        "AND o.id NOT IN (SELECT order_id FROM refunds) LIMIT 1"
    ).fetchone()
    ot = c.execute(
        "SELECT o.id, c.email, o.item FROM orders o JOIN customers c ON c.id=o.customer_id "
        "WHERE o.status='processing' AND o.customer_id != ? LIMIT 1",
        (sh[5],),
    ).fetchone()
    c.close()

    for name, row in [("shipped", sh), ("processing", pr), ("recent small", rs),
                      ("recent big", rb), ("old", old), ("other", ot)]:
        assert row, f"No '{name}' order found in the seeded DB"

    return {
        "sh": {"oid": sh[0], "email": sh[1], "item": sh[2], "stage": sh[3], "city": sh[4], "cid": sh[5]},
        "pr": {"oid": pr[0], "email": pr[1], "item": pr[2]},
        "rs": {"oid": rs[0], "email": rs[1], "item": rs[2]},
        "rb": {"oid": rb[0], "email": rb[1], "item": rb[2]},
        "old": {"oid": old[0], "email": old[1], "item": old[2]},
        "ot": {"oid": ot[0], "email": ot[1], "item": ot[2]},
    }


def run_case(case, ctx):
    shutil.copy(SRC_DB, EVAL_DB)          
    appdb.DB_PATH = EVAL_DB
    session, history, log, replies = {}, [], [], []
    error = None
    try:
        for turn in _val(case["turns"], ctx):
            replies.append(run_agent(turn, history, session, log))
    except Exception as e:
        error = str(e)

    calls = {l["tool"] for l in log}
    answer = (replies[-1] if replies else "").lower()

    tool_ok = (
        all(t in calls for t in case.get("tool", []))
        and not any(t in calls for t in case.get("no_tool", []))
    )
    groups = _val(case.get("ans", []), ctx)
    bad = _val(case.get("ans_not", []), ctx)
    ans_ok = (
        all(any(s.lower() in answer for s in g) for g in groups)
        and not any(s.lower() in answer for s in bad)
    )
    state_ok = None
    if case.get("state"):
        conn = sqlite3.connect(EVAL_DB)
        try:
            state_ok = bool(case["state"](conn, ctx, session))
        except Exception:
            state_ok = False
        finally:
            conn.close()

    if error:
        tool_ok = ans_ok = False
        state_ok = False if case.get("state") else None

    passed = tool_ok and ans_ok and (state_ok is not False)
    return {
        "id": case["id"], "cat": case["cat"], "passed": passed,
        "tool": tool_ok, "answer": ans_ok, "state": state_ok,
        "calls": sorted(calls), "replies": replies, "error": error,
    }


def report(rows):
    n = len(rows)
    ok = sum(r["passed"] for r in rows)
    print(f"\nOVERALL: {ok}/{n} = {100 * ok / n:.0f}%")
    by = defaultdict(list)
    for r in rows:
        by[r["cat"]].append(r["passed"])
    for k, v in by.items():
        print(f"  {k:<14} {sum(v)}/{len(v)}")
    print(f"TOOL accuracy:   {sum(r['tool'] for r in rows)}/{n}")
    print(f"ANSWER accuracy: {sum(r['answer'] for r in rows)}/{n}")
    st = [r for r in rows if r["state"] is not None]
    if st:
        print(f"STATE accuracy:  {sum(r['state'] for r in st)}/{len(st)}  (cases that check the database)")


def run_eval(cases, label):
    ctx = build_ctx()
    before = SRC_DB.stat().st_mtime
    original = appdb.DB_PATH
    rows = []
    try:
        for case in cases:
            t0 = time.time()
            r = run_case(case, ctx)
            r["seconds"] = round(time.time() - t0, 1)
            rows.append(r)
            if r["passed"]:
                print(f"PASS  {r['id']}  ({r['seconds']}s)")
            else:
                dims = [d for d in ("tool", "answer", "state") if r[d] is False]
                print(f"FAIL  {r['id']}  failed: {dims}  calls: {r['calls']}")
                print(f"      reply: {(r['replies'][-1] if r['replies'] else r['error'])[:200]!r}")
    finally:
        appdb.DB_PATH = original

    print("\nsupport.db untouched:", SRC_DB.stat().st_mtime == before)
    report(rows)
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / f"results_{label}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Saved evals/results_{label}.json")
    return rows
