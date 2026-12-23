"""test_tools.py - try every tool WITHOUT any AI.  Run: python scripts/test_tools.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console
from rich.table import Table

from src import tools

console = Console()

# ---- Tool 3: the main analysis, shown as a table ----
table = Table(title="analyze_stock()")
for col in ["SKU", "Stock", "Sales/day", "Days left", "Lead time", "Status", "Order qty"]:
    table.add_column(col, min_width=12 if col == "Status" else 0)
colors = {"urgent": "red", "reorder_soon": "yellow", "dead_stock": "magenta",
          "overstocked": "blue", "ok": "green"}
for r in tools.analyze_stock():
    c = colors[r["status"]]
    table.add_row(r["sku"], str(r["stock_on_hand"]),
                  f'{r["avg_daily_sales"]}' + (" ↑" if r["demand_rising"] else ""),
                  str(r["days_of_stock_left"]), str(r["supplier_lead_time_days"]),
                  f'[{c}]{r["status"]}[/{c}]', str(r["suggested_order_qty"]))
console.print(table)

# ---- Tool 2: supplier lookup, including a deliberate mistake ----
console.print("\n[bold]get_supplier('S1'):[/bold]", tools.get_supplier("S1"))
console.print("[bold]get_supplier('S9') (wrong id):[/bold]", tools.get_supplier("S9"))

# ---- Tool 4: the order drafter the model uses (it only names the supplier) ----
order = tools.draft_order_for_supplier("S3")
console.print("\n[bold]draft_order_for_supplier('S3'):[/bold]")
console.print(json.dumps(order, indent=2, default=str))
console.print("[bold]Unknown supplier id (should give a clear error):[/bold]",
              tools.draft_order_for_supplier("S9"))

# ---- The lower-level helper, with a deliberately bad order (below the minimum) ----
console.print("\n[bold]Bad order (30 < minimum 50):[/bold]",
              tools.draft_purchase_order("S1", [{"sku": "TS-RED-M", "quantity": 30}]))

# ---- Safety check: an SQL-injection style input must be treated as plain text ----
console.print("\n[bold]Injection attempt:[/bold]", tools.get_supplier("S1' OR '1'='1"))