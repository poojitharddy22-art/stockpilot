"""
test_open_orders.py - proves the "already on order" logic works.

It runs on a TEMPORARY COPY of the database, so your real data is never touched.
Run:  python scripts/test_open_orders.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console

from src import config, open_orders, tools

console = Console()

# Point everything at a throw-away copy of the database
tmp_db = Path(tempfile.mkdtemp()) / "test.db"
shutil.copy(config.DB_PATH, tmp_db)
config.DB_PATH = tmp_db

failures = 0


def check(name, ok, detail=""):
    global failures
    failures += 0 if ok else 1
    console.print(f"[{'green' if ok else 'red'}]{'PASS' if ok else 'FAIL'}[/] {name}  [dim]{detail}[/dim]")


def row(sku):
    return next(r for r in tools.analyze_stock() if r["sku"] == sku)


# 1. Before: the red T-shirt is urgent and the tool wants 150 more
before = row("TS-RED-M")
check("before: TS-RED-M is urgent, nothing on order",
      before["status"] == "urgent" and before["on_order"] == 0, f"{before['status']}, on_order {before['on_order']}")

# 2. Approve (record) the order for supplier S1
order = tools.draft_order_for_supplier("S1")
n = open_orders.record_order(order, "TEST_S1", "2026-12-17T10:00:00")
check("order recorded as on the way", n == len(order["lines"]), f"{n} line(s)")

after = row("TS-RED-M")
check("after: shelf stock unchanged, 150 on order",
      after["stock_on_hand"] == 40 and after["on_order"] == 150, f"on_order {after['on_order']}")
check("after: status is no longer urgent, nothing to reorder",
      after["status"] == "ok" and after["suggested_order_qty"] == 0, f"{after['status']}, suggest {after['suggested_order_qty']}")
check("after: days of stock left still describes the SHELF only", after["days_of_stock_left"] == before["days_of_stock_left"],
      f"{after['days_of_stock_left']} days")
check("after: the tool refuses to draft a second order for S1",
      "error" in tools.draft_order_for_supplier("S1"))

# 3. Recording the same order twice must not double count
check("recording the same order again does nothing", open_orders.record_order(order, "TEST_S1") == 0
      and row("TS-RED-M")["on_order"] == 150)

# 4. Listing
open_lines = open_orders.list_open()
check("listed as open, expected 7 days after ordering",
      len(open_lines) == 1 and open_lines[0]["expected_by"] == "2026-12-24", str(open_lines[0]["expected_by"]))

# 5. Delivery arrives
result = open_orders.receive("TEST_S1")
arrived = row("TS-RED-M")
check("received: 150 units moved onto the shelf",
      result.get("units") == 150 and arrived["stock_on_hand"] == 190 and arrived["on_order"] == 0,
      f"shelf {arrived['stock_on_hand']}, on_order {arrived['on_order']}")
check("receiving twice is refused", "error" in open_orders.receive("TEST_S1"))

# 6. The raw math can still be judged without open orders
open_orders.record_order(order, "TEST_AGAIN", "2026-12-17T10:00:00")
check("include_on_order=False ignores open orders",
      next(r for r in tools.analyze_stock(include_on_order=False) if r["sku"] == "TS-RED-M")["on_order"] == 0)

console.print(f"\n[bold]{'All checks passed.' if not failures else f'{failures} check(s) FAILED.'}[/bold]")
shutil.rmtree(tmp_db.parent, ignore_errors=True)
sys.exit(1 if failures else 0)