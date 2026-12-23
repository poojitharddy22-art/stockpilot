"""
evaluate.py - grade StockPilot against the hidden answer key.

Run:
  python scripts/evaluate.py                 # tool accuracy + 5 fast-mode runs
  python scripts/evaluate.py --no-model      # tool accuracy only (instant, no Ollama)
  python scripts/evaluate.py --runs 10       # more fast-mode runs
  python scripts/evaluate.py --agent 3       # also grade 3 runs of the slow agent loop
  python scripts/evaluate.py --model llama3.2:3b   # grade a different model

Three questions, three parts:
  A. Are the TOOLS right?   (no model involved: planted problems vs. what the tools report)
  B. Is FAST MODE reliable? (orders correct? AI advice accepted by the checker? how long?)
  C. Is the AGENT LOOP reliable? (optional, slow: same orders? did the summary invent products?)

Results are saved to docs/evaluation_<model>.md so you can put them in the README.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console
from rich.table import Table

from src import config, tools

console = Console()
ROOT = Path(__file__).resolve().parent.parent

# ----------------------------------------------------------------------------
# THE ANSWER KEY. What SHOULD the tools say about each planted product?
# (From the scenarios in scripts/generate_data.py; the demand numbers come from
#  the answer_key table in the database, which the agent never sees.)
# ----------------------------------------------------------------------------
EXPECTED_STATUS = {
    "TS-RED-M": "urgent",         # sells ~6.7/day, only 40 left, 7-day delivery
    "TS-WHT-M": "ok",
    "HD-GRY-L": "ok",
    "DJ-BLU-M": "overstocked",    # 300 units, sells ~1.3/day
    "JN-SLM-32": "reorder_soon",  # low-ish stock
    "JN-RLX-34": "ok",
    "SN-WHT-9": "urgent",         # 21-day delivery: long lead time
    "SN-BLK-9": "urgent",         # 21-day delivery + low stock
    "BT-TAN-8": "dead_stock",     # stopped selling
    "SC-LIN-OS": "reorder_soon",  # trending up
    "BG-CNV-OS": "ok",
    "CP-BLK-OS": "ok",
}
WEEKEND_FACTOR = (5 * 1.0 + 2 * 1.4) / 7   # the generator sells 40% more on Sat/Sun
DEMAND_TOLERANCE = 0.40                     # sales are random (Poisson): allow +/-40%


def part_a():
    """Check the tools against the answer key. Returns a list of (check, passed, detail)."""
    key = tools._query("SELECT sku, base_demand, trend FROM answer_key").set_index("sku")
    stock = {r["sku"]: r for r in tools.analyze_stock(include_on_order=False)}
    checks = []

    for sku, expected in EXPECTED_STATUS.items():
        got = stock[sku]["status"]
        checks.append((f"status of {sku}", got == expected, f"expected {expected}, got {got}"))

    for sku, row in key.iterrows():
        should_rise = row["trend"] == "rising"
        got = stock[sku]["demand_rising"]
        checks.append((f"rising-demand flag of {sku}", got == should_rise,
                       f"expected {should_rise}, got {got}"))

    signed = []
    for sku, row in key.iterrows():
        if row["trend"] != "flat":
            continue
        truth = row["base_demand"] * WEEKEND_FACTOR
        est = stock[sku]["avg_daily_sales"]
        signed.append((est - truth) / truth)
        err = abs(est - truth) / truth
        checks.append((f"demand estimate of {sku}", err <= DEMAND_TOLERANCE,
                       f"true {truth:.1f}/day, estimated {est:.1f}/day ({err:.0%} off)"))
    return checks, sum(signed) / len(signed)


def _reference_orders():
    """What the orders SHOULD be: straight from the tools, with no model involved."""
    stock = tools.analyze_stock()
    sids = sorted({r["supplier_id"] for r in stock if r["status"] in ("urgent", "reorder_soon")})
    return {sid: tools.draft_order_for_supplier(sid) for sid in sids}


def _signature(drafts):
    """A comparable fingerprint of a set of orders: {supplier: {sku: quantity}}."""
    return {d["supplier_id"]: {l["sku"]: l["quantity"] for l in d["lines"]} for d in drafts}


def _most_urgent_name(drafts):
    lines = [(l["days_of_stock_left"], l["product_name"]) for d in drafts for l in d["lines"]]
    return min(lines)[1] if lines else None


def part_b(runs):
    from src.pipeline import run_pipeline
    ref = _signature(list(_reference_orders().values()))
    rows = []
    for i in range(1, runs + 1):
        console.print(f"[dim]Fast-mode run {i}/{runs}...[/dim]")
        r = run_pipeline(verbose=False)
        advice = r["answer"].split("ADVICE", 1)[-1]
        ai_ok = "written by the AI" in advice
        rows.append({
            "orders_correct": _signature(r["drafts"]) == ref,
            "ai_accepted": ai_ok,
            "first_try": ai_ok and r["steps"] == 1,
            "names_urgent": bool(_most_urgent_name(r["drafts"])) and _most_urgent_name(r["drafts"]) in advice,
            "seconds": r["seconds"],
        })
    return rows


def part_c(runs):
    from src.agent import run_agent
    ref = _signature(list(_reference_orders().values()))
    stock = tools.analyze_stock()
    all_names = [r["product_name"] for r in stock]
    rows = []
    for i in range(1, runs + 1):
        console.print(f"[dim]Agent-loop run {i}/{runs} (slow)...[/dim]")
        t0 = time.perf_counter()
        r = run_agent("Check our stock and prepare this week's orders.", verbose=False)
        secs = round(time.perf_counter() - t0, 1)
        allowed = {l["product_name"] for d in r["drafts"] for l in d["lines"]}
        allowed |= {x["product_name"] for x in stock if x["status"] in ("overstocked", "dead_stock")}
        invented = [n for n in all_names if n.lower() in r["answer"].lower() and n not in allowed]
        rows.append({
            "finished": r["stopped"] == "finished",
            "orders_correct": _signature(r["drafts"]) == ref,
            "no_invented_products": not invented,
            "invented": invented,
            "steps": r["steps"],
            "seconds": secs,
        })
    return rows


def pct(rows, key):
    return f"{sum(1 for r in rows if r[key])}/{len(rows)}"


def avg(rows, key):
    return round(sum(r[key] for r in rows) / len(rows), 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5, help="fast-mode runs (default 5)")
    ap.add_argument("--agent", type=int, default=0, help="also grade this many agent-loop runs")
    ap.add_argument("--model", help="grade this Ollama model instead of the one in .env")
    ap.add_argument("--no-model", action="store_true", help="only grade the tools (no Ollama)")
    args = ap.parse_args()
    if args.model:
        config.OLLAMA_MODEL = args.model

    md = [f"# StockPilot evaluation - model `{config.OLLAMA_MODEL}`", ""]

    # ---------------- Part A
    console.rule("[bold]A. Are the tools right?  (planted problems vs. answer key)")
    checks, bias = part_a()
    table = Table()
    for col in ["Check", "Result", "Detail"]:
        table.add_column(col)
    for name, ok, detail in checks:
        table.add_row(name, "[green]PASS[/green]" if ok else "[red]FAIL[/red]", detail)
    console.print(table)
    passed = sum(1 for _, ok, _ in checks if ok)
    console.print(f"[bold]Tools: {passed}/{len(checks)} checks passed ({passed / len(checks):.0%})[/bold]")
    bias_note = (f"Average demand estimate is {bias:+.0%} versus the truth "
                 "(the tool plans for the higher of its two averages on purpose, so it leans high).")
    console.print(bias_note)
    md += ["## A. Tool accuracy (no model involved)", "",
           f"**{passed}/{len(checks)} checks passed ({passed / len(checks):.0%})**", "", bias_note, "",
           "| Check | Result | Detail |", "|---|---|---|"]
    md += [f"| {n} | {'PASS' if ok else 'FAIL'} | {d} |" for n, ok, d in checks]

    if args.no_model:
        _save(md)
        return

    # ---------------- Part B
    console.rule(f"[bold]B. Is fast mode reliable?  ({args.runs} runs, model {config.OLLAMA_MODEL})")
    try:
        b = part_b(args.runs)
    except Exception as e:  # e.g. Ollama not running
        console.print(f"[red]Could not run fast mode: {type(e).__name__}: {e}[/red]")
        _save(md)
        return
    tb = Table()
    for col in ["Measure", "Score"]:
        tb.add_column(col)
    rowsb = [
        ("Orders identical to the reference orders", pct(b, "orders_correct")),
        ("AI advice accepted by the checker", pct(b, "ai_accepted")),
        ("AI advice accepted on the FIRST try", pct(b, "first_try")),
        ("Advice names the most urgent product", pct(b, "names_urgent")),
        ("Average time per run (seconds)", str(avg(b, "seconds"))),
    ]
    for m, s in rowsb:
        tb.add_row(m, s)
    console.print(tb)
    md += ["", f"## B. Fast mode ({args.runs} runs)", "", "| Measure | Score |", "|---|---|"]
    md += [f"| {m} | {s} |" for m, s in rowsb]

    # ---------------- Part C
    if args.agent:
        console.rule(f"[bold]C. Is the agent loop reliable?  ({args.agent} runs, slow)")
        c = part_c(args.agent)
        tc = Table()
        for col in ["Measure", "Score"]:
            tc.add_column(col)
        rowsc = [
            ("Finished (did not stop early)", pct(c, "finished")),
            ("Orders identical to the reference orders", pct(c, "orders_correct")),
            ("Summary mentions no product outside the report", pct(c, "no_invented_products")),
            ("Average model calls per run", str(avg(c, "steps"))),
            ("Average time per run (seconds)", str(avg(c, "seconds"))),
        ]
        for m, s in rowsc:
            tc.add_row(m, s)
        console.print(tc)
        invented = sorted({n for r in c for n in r["invented"]})
        if invented:
            console.print(f"[yellow]Products the agent mentioned that were not in the report: {invented}[/yellow]")
        md += ["", f"## C. Agent loop ({args.agent} runs)", "", "| Measure | Score |", "|---|---|"]
        md += [f"| {m} | {s} |" for m, s in rowsc]

    _save(md)


def _save(md):
    out = ROOT / "docs"
    out.mkdir(exist_ok=True)
    name = config.OLLAMA_MODEL.replace(":", "-").replace("/", "-")
    path = out / f"evaluation_{name}.md"
    path.write_text("\n".join(md) + "\n", encoding="utf-8")
    console.print(f"\n[bold]Saved: {path.relative_to(ROOT)}[/bold]")


if __name__ == "__main__":
    main()