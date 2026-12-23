"""
pipeline.py - the FAST way to prepare orders.

The agent loop in agent.py lets the model decide every step. That is flexible,
but on a laptop CPU every decision costs a minute or more, and the model can
still slip (wrong product, invented numbers).

This file does the same job with a different split of work:

    CODE  does the fixed steps  : analyze stock -> draft one order per supplier
    CODE  writes the facts      : what to order, how much, why, totals
    MODEL writes ONE thing      : a short paragraph of advice
    CODE  checks the model      : every number and product name must come from the facts

Result: 1 model call instead of ~7, and the model cannot invent an order.
"""
import re
import time

import ollama
from rich.console import Console

from src import config
from src.tool_registry import run_tool

console = Console()

ADVICE_PROMPT = """You are StockPilot, a restocking assistant for a small clothing boutique.
Below are FACTS calculated by software. Write ONE short paragraph (2 to 3 sentences) of
advice for the shop owner:
- say which order is most urgent and why;
- suggest what to do with the overstocked or dead-stock items (for example a clearance
  sale or a bundle), if there are any.
Rules: use ONLY the product names and numbers that appear in the FACTS. Do not mention
percentages or any other number. Plain text only: no lists, no headings, no quotation marks.
Never say an order has been sent: they are drafts waiting for approval.

FACTS:
{facts}"""

_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _facts_text(drafts, parked):
    """The facts the model is allowed to talk about, as plain text."""
    lines = []
    for d in drafts:
        for l in d["lines"]:
            lines.append(f'ORDER: {l["product_name"]} from {d["supplier_name"]}: {l["quantity"]} units, '
                         f'{l["days_of_stock_left"]} days of stock left, status {l["status"]}')
    for r in parked:
        left = f'{r["days_of_stock_left"]} days of stock' if r["days_of_stock_left"] is not None \
            else "no recent sales"
        lines.append(f'DO NOT REORDER: {r["product_name"]} is {r["status"]} ({left})')
    return "\n".join(lines)


def _check_advice(text, facts, all_names):
    """Return None if the advice is grounded in the facts, else a short reason."""
    allowed = set(_NUMBER.findall(facts))
    for n in _NUMBER.findall(text):
        if n not in allowed:
            return f"mentions the number {n}, which is not in the facts"
    for name in all_names:
        if name.lower() in text.lower() and name.lower() not in facts.lower():
            return f"mentions {name}, which is not part of this report"
    return None


def _fallback_advice(drafts, parked):
    """Plain template used if the model is down or fails the grounding check."""
    parts = []
    lines = [(l["days_of_stock_left"], l["product_name"]) for d in drafts for l in d["lines"]]
    if lines:
        days, name = min(lines)
        parts.append(f"Approve the drafted orders, starting with the most urgent: "
                     f"{name} has only {days} days of stock left.")
    if parked:
        names = ", ".join(r["product_name"] for r in parked)
        parts.append(f"Do not reorder {names}; consider a clearance sale or a bundle offer.")
    return " ".join(parts) or "Nothing needs ordering right now."


def _build_report(drafts, parked, advice, advice_note):
    """Plain text that also reads well as markdown: blank lines between blocks."""
    blocks = ["ORDERS DRAFTED (waiting for your approval)"]
    for d in drafts:
        blocks.append(f'{d["supplier_name"]} - ${d["order_total"]:,.2f}')
        blocks.append("\n".join(
            f'- {l["product_name"]}: {l["quantity"]} units '
            f'({l["days_of_stock_left"]} days of stock left, {l["status"]})' for l in d["lines"]))
    if not drafts:
        blocks.append("Nothing needs ordering right now.")
    if parked:
        blocks.append("DO NOT REORDER")
        rows = []
        for r in parked:
            left = f'{r["days_of_stock_left"]} days of stock' if r["days_of_stock_left"] is not None \
                else "no recent sales"
            rows.append(f'- {r["product_name"]}: {r["status"]} ({left})')
        blocks.append("\n".join(rows))
    blocks.append(f"ADVICE ({advice_note})")
    blocks.append(advice)
    return "\n\n".join(blocks)


def run_pipeline(task: str = "", max_steps: int = None, client=None, verbose: bool = True) -> dict:
    """
    Same return shape as run_agent(), plus timing info:
      answer, drafts, steps (= model calls), stopped, seconds, timings
    `task` and `max_steps` are accepted only so it can be swapped in for run_agent().
    """
    timings = {}
    t_start = time.perf_counter()

    # 1. CODE: analyze the stock
    t0 = time.perf_counter()
    stock = run_tool("analyze_stock", {})
    timings["analyze stock"] = time.perf_counter() - t0
    if not isinstance(stock, list):
        return {"answer": f"WARNING: stock analysis failed: {stock}", "drafts": [], "steps": 0,
                "stopped": "incomplete", "seconds": round(time.perf_counter() - t_start, 1),
                "timings": timings}

    # 2. CODE: one order per supplier that has urgent / reorder_soon products
    t0 = time.perf_counter()
    needed = sorted({r["supplier_id"] for r in stock if r["status"] in ("urgent", "reorder_soon")})
    drafts = []
    for sid in needed:
        result = run_tool("draft_order_for_supplier", {"supplier_id": sid})
        if isinstance(result, dict) and "error" not in result:
            drafts.append(result)
        elif verbose:
            console.print(f"[red]Could not draft an order for {sid}:[/red] {result}")
    timings["draft orders"] = time.perf_counter() - t0
    parked = [r for r in stock if r["status"] in ("overstocked", "dead_stock")]

    # 3. MODEL: write the advice paragraph (the only model call)
    facts = _facts_text(drafts, parked)
    all_names = [r["product_name"] for r in stock]
    advice, advice_note, calls = None, "template - the AI advice was not available", 0
    t0 = time.perf_counter()
    try:
        client = client or ollama.Client(host=config.OLLAMA_HOST)
        for attempt in range(2):  # one retry if the advice fails the grounding check
            response = client.chat(
                model=config.OLLAMA_MODEL,
                messages=[{"role": "user", "content": ADVICE_PROMPT.format(facts=facts)}],
                options={"temperature": 0.2, "num_ctx": config.NUM_CTX, "num_predict": 200},
                keep_alive="30m",
            )
            calls += 1
            text = (response.message.content or "").strip()
            problem = _check_advice(text, facts, all_names) if text else "empty answer"
            if problem is None:
                advice, advice_note = text, "written by the AI, checked against the data"
                break
            if verbose:
                console.print(f"[yellow]ADVICE REJECTED ({problem}).[/yellow]")
            advice_note = f"template - the AI advice was rejected: {problem}"
    except Exception as e:  # Ollama not running, timeout, ...
        advice_note = f"template - the AI could not be reached ({type(e).__name__})"
    timings["AI advice"] = time.perf_counter() - t0

    if advice is None:
        advice = _fallback_advice(drafts, parked)

    seconds = round(time.perf_counter() - t_start, 1)
    report = _build_report(drafts, parked, advice, advice_note)
    complete = len(drafts) == len(needed)  # did EVERY supplier that needs an order get one?
    if not complete:
        report = "WARNING: INCOMPLETE. Some orders could not be drafted.\n\n" + report
    return {
        "answer": report,
        "drafts": drafts,
        "steps": calls,
        "stopped": "finished" if complete else "incomplete",
        "seconds": seconds,
        "timings": {k: round(v, 1) for k, v in timings.items()},
    }