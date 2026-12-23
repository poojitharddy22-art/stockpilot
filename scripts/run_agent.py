"""
run_agent.py - prepare this week's orders, save the drafts, then ask you to review.
Run:  python scripts/run_agent.py            (fast mode)
      python scripts/run_agent.py --agent    (the model decides every step)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm
from rich.table import Table

from src import config, outbox
from src.agent import run_agent
from src.pipeline import run_pipeline
from src.audit import log_event
from src.review_cli import review

console = Console()

TASK = "Check our stock and prepare this week's orders."

console.print(Panel(TASK, title="TASK", border_style="magenta"))
log_event("run_started", task=TASK, model=config.OLLAMA_MODEL)
USE_AGENT = "--agent" in sys.argv   # default is the fast pipeline
result = run_agent(TASK) if USE_AGENT else run_pipeline(TASK)
log_event("run_finished", stopped=result["stopped"], steps=result["steps"],
          seconds=result.get("seconds"), mode="agent" if USE_AGENT else "fast",
          suppliers_drafted=[d["supplier_id"] for d in result["drafts"]])

console.rule("[bold]SUMMARY")
console.print(result["answer"])

if result["drafts"]:
    table = Table(title="Drafted purchase orders (calculated by our tools)")
    for col in ["Supplier", "Items", "Order total"]:
        table.add_column(col)
    for d in result["drafts"]:
        items = ", ".join(f'{l["quantity"]} x {l["sku"]}' for l in d["lines"])
        table.add_row(d["supplier_name"], items, f'${d["order_total"]:,.2f}')
    console.print(table)

console.print(f"\nModel calls: {result['steps']}  |  Stopped because: {result['stopped']}"
              f"  |  Time: {result.get('seconds', '?')}s  {result.get('timings', '')}")

# The agent only PROPOSES. Save the drafts; a human decides what happens next.
saved = outbox.save_drafts(result["drafts"])
if saved:
    console.print(f"\n[bold]{len(saved)} draft(s) saved to outbox/pending/. Nothing has been sent.[/bold]")
    if Confirm.ask("Review them now?", default=True):
        review()
    else:
        console.print("OK. Run [cyan]python scripts/review_orders.py[/cyan] whenever you are ready.")