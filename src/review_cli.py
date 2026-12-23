"""
review_cli.py - the terminal screen where a human approves or rejects drafts.
"""
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from src import config, outbox

console = Console()


def review() -> None:
    pending = outbox.list_pending()
    if not pending:
        console.print("[green]No drafts waiting for review.[/green]")
        return

    console.rule(f"[bold]{len(pending)} draft order(s) waiting for your decision")
    for record in pending:
        order = record["order"]
        console.print(Panel(record["email"], title=f"{order['supplier_name']}  |  ${order['order_total']:,.2f}",
                            border_style="cyan"))
        if record["needs_extra_approval"]:
            console.print(f"[bold red]Above your ${config.ORDER_APPROVAL_LIMIT:,.0f} approval limit: "
                          "extra confirmation required.[/bold red]")

        choice = Prompt.ask("Approve (a), reject (r) or skip (s)?", choices=["a", "r", "s"], default="s")

        if choice == "a":
            if record["needs_extra_approval"]:
                if Prompt.ask("Type APPROVE to confirm this large order") != "APPROVE":
                    console.print("[yellow]Not confirmed. Left pending.[/yellow]\n")
                    continue
            outbox.approve(order["supplier_id"])
            console.print("[green]Approved. Filed in outbox/sent/ (sending is simulated).[/green]\n")
        elif choice == "r":
            reason = Prompt.ask("Reason (optional)", default="")
            outbox.reject(order["supplier_id"], reason)
            console.print("[red]Rejected. Filed in outbox/rejected/. Nothing was sent.[/red]\n")
        else:
            console.print("[yellow]Skipped. Still pending.[/yellow]\n")