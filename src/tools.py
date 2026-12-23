"""
tools.py - the agent's toolbox.

Each tool is a plain Python function that:
  * takes simple inputs (text / numbers)
  * returns simple outputs (dicts / lists that can be turned into JSON text)
  * does its own math, so the LLM never has to calculate anything

Data now lives in a SQLite database (data/stockpilot.db). Rule for this file:
NEVER paste a value into an SQL string. Always pass it separately with a
? placeholder (see _query). The model's inputs are untrusted!
"""
import math
import sqlite3
from contextlib import closing

import pandas as pd

from src import config, open_orders

# ---- Business rules (easy to change, and easy to explain in an interview) ----
WINDOW_DAYS = 14        # how many recent days we average to estimate demand
SAFETY_DAYS = 7         # extra buffer on top of the supplier lead time
REVIEW_DAYS = 14        # we plan to order again in ~2 weeks, so cover that too
OVERSTOCK_DAYS = 90     # more than this many days of stock = overstocked
RISING_THRESHOLD = 1.5  # last-7-day demand 50% above the long-run baseline = "rising"


# ------------------------------------------------------------ database access
def _query(sql: str, params=()) -> pd.DataFrame:
    """
    Run a SELECT query and return the rows as a DataFrame.

    Values go in `params` and are matched to the ? (or :name) placeholders
    in the SQL. The database treats them purely as DATA, never as SQL code.
    """
    if not config.DB_PATH.exists():
        raise FileNotFoundError(
            f"Database not found at {config.DB_PATH}. Run: python scripts/generate_data.py"
        )
    # closing() makes sure the connection is always closed afterwards
    with closing(sqlite3.connect(config.DB_PATH)) as conn:
        return pd.read_sql_query(sql, conn, params=params)


# ------------------------------------------------------------ TOOL 1
def get_inventory() -> list:
    """List every product with its current stock on hand."""
    df = _query("""
        SELECT sku, product_name, category, supplier_id,
               stock_on_hand, unit_cost, min_order_qty
        FROM inventory
        ORDER BY rowid
    """)
    return df.to_dict(orient="records")


# ------------------------------------------------------------ TOOL 2
def get_supplier(supplier_id: str) -> dict:
    """Look up one supplier: contact, email and delivery lead time."""
    df = _query("SELECT * FROM suppliers WHERE supplier_id = ?", (str(supplier_id),))
    if df.empty:
        # Return a clear error message instead of crashing: the LLM can read
        # it and correct itself.
        valid = _query("SELECT supplier_id FROM suppliers ORDER BY rowid")["supplier_id"].tolist()
        return {"error": f"No supplier '{supplier_id}'. Valid ids: {valid}"}
    return df.iloc[0].to_dict()


# ------------------------------------------------------------ TOOL 3
def analyze_stock(include_on_order: bool = True) -> list:
    """
    The "brain" of the math. For every product work out:
      - how fast it sells,
      - how many days of stock are left,
      - whether that's a problem given the supplier's lead time,
      - how many units to order if so.
    Results are sorted with the most urgent first.

    Stock that is already ORDERED (approved, not yet arrived) counts as covered:
    status and order quantities use "inventory position" = shelf + on order.
    (include_on_order=False ignores open orders; the evaluation script uses that.)
    """
    # JOIN: attach each product's supplier lead time to the product row
    products = _query("""
        SELECT i.sku, i.product_name, i.supplier_id, i.stock_on_hand,
               i.min_order_qty, s.lead_time_days
        FROM inventory AS i
        JOIN suppliers AS s ON s.supplier_id = i.supplier_id
        ORDER BY i.rowid
    """)

    # GROUP BY + SUM: let the DATABASE add up the sales for each time window.
    # "last" = the most recent sales date, which we treat as "today".
    demand = _query("""
        WITH last AS (SELECT MAX(date) AS d FROM sales)
        SELECT s.sku,
               SUM(CASE WHEN s.date > date(last.d, :w14) THEN s.units_sold ELSE 0 END) AS units_14,
               SUM(CASE WHEN s.date > date(last.d, :w7)  THEN s.units_sold ELSE 0 END) AS units_7,
               SUM(CASE WHEN s.date <= date(last.d, :w30) THEN s.units_sold ELSE 0 END) AS base_units,
               SUM(CASE WHEN s.date <= date(last.d, :w30) THEN 1 ELSE 0 END) AS base_days
        FROM sales AS s CROSS JOIN last
        GROUP BY s.sku
    """, params={"w14": f"-{WINDOW_DAYS} days", "w7": "-7 days", "w30": "-30 days"})
    demand = demand.set_index("sku")
    on_order_map = open_orders.on_order_totals() if include_on_order else {}

    results = []
    for p in products.itertuples():
        if p.sku in demand.index:
            d = demand.loc[p.sku]
            units_14, units_7 = int(d["units_14"]), int(d["units_7"])
            base_units, base_days = int(d["base_units"]), int(d["base_days"])
        else:  # a product with no sales rows at all
            units_14 = units_7 = base_units = base_days = 0

        avg_14 = units_14 / WINDOW_DAYS
        avg_7 = units_7 / 7
        avg_baseline = base_units / base_days if base_days else 0

        # Plan for the HIGHER of the two recent averages: when in doubt,
        # assume demand is the faster one (running out costs more than a little extra stock).
        daily_demand = max(avg_14, avg_7)

        rising = avg_baseline > 0 and avg_7 > RISING_THRESHOLD * avg_baseline
        lead_time = int(p.lead_time_days)

        # Stock already ordered counts as "ours": inventory position = shelf + on order
        on_order = int(on_order_map.get(p.sku, 0))
        position = int(p.stock_on_hand) + on_order

        # --- Days of stock left, and a status ---
        if daily_demand == 0:
            days_left = None
            status = "dead_stock"   # nothing sold recently
        else:
            days_left = round(p.stock_on_hand / daily_demand, 1)       # what is on the shelf now
            days_covered = round(position / daily_demand, 1)           # shelf + already on the way
            if days_covered < lead_time:
                status = "urgent"        # even with orders on the way, runs out BEFORE a delivery
            elif days_covered < lead_time + SAFETY_DAYS + (REVIEW_DAYS if rising else 0):
                # Tight, so order now. Rising demand gets an earlier warning,
                # because tomorrow's sales will be higher than today's average.
                status = "reorder_soon"
            elif days_covered > OVERSTOCK_DAYS:
                status = "overstocked"
            else:
                status = "ok"

        # --- How many to order? ---
        suggested_qty = 0
        if status in ("urgent", "reorder_soon"):
            target_days = lead_time + SAFETY_DAYS + REVIEW_DAYS
            needed = math.ceil(daily_demand * target_days - position)
            # suppliers sell in minimum chunks: round UP to the next multiple
            chunks = max(1, math.ceil(needed / p.min_order_qty))
            suggested_qty = chunks * int(p.min_order_qty)

        results.append({
            "sku": p.sku,
            "product_name": p.product_name,
            "supplier_id": p.supplier_id,
            "stock_on_hand": int(p.stock_on_hand),
            "on_order": on_order,
            "avg_daily_sales": round(daily_demand, 1),
            "demand_rising": bool(rising),
            "days_of_stock_left": days_left,
            "supplier_lead_time_days": lead_time,
            "status": status,
            "suggested_order_qty": int(suggested_qty),
        })

    # Most urgent first
    order = {"urgent": 0, "reorder_soon": 1, "dead_stock": 2, "overstocked": 3, "ok": 4}
    results.sort(key=lambda r: order[r["status"]])
    return results


# ------------------------------------------------------------ helper (not a tool)
def draft_purchase_order(supplier_id: str, items: list) -> dict:
    """
    Build a purchase order for one supplier. items = [{"sku": ..., "quantity": ...}].
    Looks up costs itself and totals them, so the LLM never does arithmetic.
    This only PREPARES the order. Nothing is sent.

    Our code calls this one. The model does NOT: it uses draft_order_for_supplier
    below, which has far fewer ways to go wrong.
    """
    supplier = get_supplier(supplier_id)
    if "error" in supplier:
        return supplier

    lines, total = [], 0.0
    for item in items:
        if not isinstance(item, dict):
            return {"error": "Each item must look like {'sku': ..., 'quantity': ...}"}
        df = _query(
            "SELECT sku, product_name, supplier_id, unit_cost, min_order_qty "
            "FROM inventory WHERE sku = ?",
            (str(item.get("sku")),),
        )
        if df.empty:
            return {"error": f"Unknown sku '{item.get('sku')}'"}
        row = df.iloc[0]
        if row["supplier_id"] != supplier_id:
            return {"error": f"{row['sku']} is not sold by {supplier_id}"}

        try:
            qty = int(item["quantity"])
        except (KeyError, TypeError, ValueError):
            return {"error": f"{row['sku']}: quantity must be a whole number"}
        if qty < row["min_order_qty"]:
            return {"error": f"{row['sku']}: minimum order is {row['min_order_qty']}, got {qty}"}

        line_total = round(qty * float(row["unit_cost"]), 2)
        total += line_total
        lines.append({"sku": row["sku"], "product_name": row["product_name"],
                      "quantity": qty, "unit_cost": float(row["unit_cost"]),
                      "line_total": line_total})

    return {
        "supplier_id": supplier_id,
        "supplier_name": supplier["supplier_name"],
        "supplier_email": supplier["email"],
        "contact_name": supplier["contact_name"],
        "lead_time_days": int(supplier["lead_time_days"]),
        "lines": lines,
        "order_total": round(total, 2),
    }


# ------------------------------------------------------------ TOOL 4
def draft_order_for_supplier(supplier_id: str) -> dict:
    """
    Draft the purchase order for ONE supplier. The model only names the supplier:
    THIS CODE decides which products and how many, straight from analyze_stock.
    That removes the chance of the model choosing wrong products or quantities.
    """
    supplier = get_supplier(supplier_id)
    if "error" in supplier:
        return supplier

    analysis = [r for r in analyze_stock()
                if r["supplier_id"] == supplier_id and r["status"] in ("urgent", "reorder_soon")]
    if not analysis:
        return {"error": f"Nothing needs ordering from {supplier_id} right now. "
                         "Do not draft an order for this supplier."}

    order = draft_purchase_order(
        supplier_id,
        [{"sku": r["sku"], "quantity": r["suggested_order_qty"]} for r in analysis],
    )
    if "error" in order:
        return order

    # Add the reason for each line, so the report can explain WHY we're ordering
    why = {r["sku"]: r for r in analysis}
    for line in order["lines"]:
        line["status"] = why[line["sku"]]["status"]
        line["days_of_stock_left"] = why[line["sku"]]["days_of_stock_left"]
    return order