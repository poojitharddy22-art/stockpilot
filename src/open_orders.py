"""
open_orders.py - orders that were APPROVED but have not ARRIVED yet.

Without this, StockPilot only knows the stock on the shelf. If you approved 150
T-shirts this morning, tomorrow's run would see the same empty shelf and order
150 more. With it, stock on the way counts toward what we already have:

    inventory position = stock on the shelf + stock already on order

Each approved order line is stored in the database table `open_orders`.
When the delivery arrives, receive() moves the units onto the shelf.

This file talks to the database directly (it does NOT import tools.py), so that
tools.py can import it without a circular import.
"""
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta

from src import config


def _connect():
    if not config.DB_PATH.exists():
        raise FileNotFoundError(f"Database not found at {config.DB_PATH}. Run: python scripts/generate_data.py")
    conn = sqlite3.connect(config.DB_PATH)
    # Create the table the first time it is needed (a no-op after that)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS open_orders (
            order_ref   TEXT NOT NULL,
            supplier_id TEXT NOT NULL,
            sku         TEXT NOT NULL,
            quantity    INTEGER NOT NULL,
            ordered_at  TEXT NOT NULL,
            expected_by TEXT NOT NULL,
            status      TEXT NOT NULL DEFAULT 'open'
        )""")
    return conn


def record_order(order: dict, order_ref: str, ordered_at: str = None) -> int:
    """
    Remember an approved order as 'on the way'. Returns how many lines were stored.
    Recording the same order_ref twice does nothing (so a repeat can't double-count).
    """
    ordered_on = date.fromisoformat((ordered_at or datetime.now().isoformat())[:10])
    expected = ordered_on + timedelta(days=int(order["lead_time_days"]))
    with closing(_connect()) as conn, conn:   # `with conn` = one transaction: all lines or none
        if conn.execute("SELECT 1 FROM open_orders WHERE order_ref = ?", (order_ref,)).fetchone():
            return 0
        conn.executemany(
            "INSERT INTO open_orders (order_ref, supplier_id, sku, quantity, ordered_at, expected_by) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(order_ref, order["supplier_id"], l["sku"], int(l["quantity"]),
              ordered_on.isoformat(), expected.isoformat()) for l in order["lines"]],
        )
    return len(order["lines"])


def on_order_totals() -> dict:
    """{sku: units on the way}, counting only orders that have not arrived."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT sku, SUM(quantity) FROM open_orders WHERE status = 'open' GROUP BY sku").fetchall()
    return {sku: int(qty) for sku, qty in rows}


def list_open() -> list:
    """Every line still on the way, with names, for display."""
    with closing(_connect()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT o.order_ref, o.supplier_id, s.supplier_name, o.sku, i.product_name,
                   o.quantity, o.ordered_at, o.expected_by
            FROM open_orders AS o
            JOIN suppliers AS s ON s.supplier_id = o.supplier_id
            JOIN inventory AS i ON i.sku = o.sku
            WHERE o.status = 'open'
            ORDER BY o.ordered_at, o.order_ref, o.sku""").fetchall()
    return [dict(r) for r in rows]


def receive(order_ref: str) -> dict:
    """
    The delivery arrived: add its units to the shelf stock and close the order.
    Everything happens in ONE transaction, so it is never half done.
    """
    with closing(_connect()) as conn, conn:
        lines = conn.execute(
            "SELECT sku, quantity FROM open_orders WHERE order_ref = ? AND status = 'open'",
            (order_ref,)).fetchall()
        if not lines:
            return {"error": f"No open order '{order_ref}' (already received?)"}
        for sku, qty in lines:
            conn.execute("UPDATE inventory SET stock_on_hand = stock_on_hand + ? WHERE sku = ?", (qty, sku))
        conn.execute("UPDATE open_orders SET status = 'received' WHERE order_ref = ?", (order_ref,))
    return {"order_ref": order_ref, "lines": len(lines), "units": sum(q for _, q in lines)}