"""
generate_data.py - creates fake-but-realistic shop data for StockPilot.

Creates three CSV files in data/:
  suppliers.csv  - who we buy from, and how long delivery takes
  inventory.csv  - what we sell and how much is on the shelf right now
  sales.csv      - one row per product per day for the last 90 days

Run from the project root:  python scripts/generate_data.py
"""
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from src import config

# A fixed "seed" makes the randomness repeatable: everyone who runs this
# script gets the same data. Essential for testing and for demos.
rng = np.random.default_rng(42)

DAYS = 90
END_DATE = date.today() - timedelta(days=1)  # sales up to yesterday

# ---------------------------------------------------------------- suppliers
suppliers = pd.DataFrame([
    # supplier_id, name, contact, email, lead_time_days
    ("S1", "Threadline Textiles", "Maya Patel", "orders@threadline.example", 7),
    ("S2", "Urban Denim Co", "Luis Ortega", "sales@urbandenim.example", 10),
    ("S3", "StepForward Footwear", "Chen Wei", "wholesale@stepforward.example", 21),
    ("S4", "Gilded Accessories", "Amara Okafor", "hello@gildedacc.example", 5),
], columns=["supplier_id", "supplier_name", "contact_name", "email", "lead_time_days"])

# ---------------------------------------------------------------- products
# sku, name, category, supplier, cost, price, stock_now, min_order_qty,
# base daily demand, trend ("flat" | "rising" | "dead")
products = [
    ("TS-RED-M", "Red Cotton T-Shirt (M)",  "Tops",        "S1",  6.0, 18.0,  40, 50, 6.0, "flat"),   # will run out soon
    ("TS-WHT-M", "White Cotton T-Shirt (M)", "Tops",       "S1",  6.0, 18.0, 160, 50, 5.0, "flat"),   # healthy
    ("HD-GRY-L", "Grey Hoodie (L)",          "Tops",       "S1", 14.0, 42.0,  75, 25, 2.5, "flat"),   # healthy
    ("DJ-BLU-M", "Denim Jacket (M)",         "Outerwear",  "S2", 28.0, 85.0, 300, 20, 1.2, "flat"),   # OVERSTOCKED
    ("JN-SLM-32", "Slim Jeans (32)",         "Bottoms",    "S2", 18.0, 55.0,  45, 30, 3.0, "flat"),   # low-ish
    ("JN-RLX-34", "Relaxed Jeans (34)",      "Bottoms",    "S2", 18.0, 55.0, 110, 30, 2.0, "flat"),
    ("SN-WHT-9", "White Sneakers (9)",       "Footwear",   "S3", 22.0, 70.0,  60, 24, 2.8, "flat"),   # long lead time
    ("SN-BLK-9", "Black Sneakers (9)",       "Footwear",   "S3", 22.0, 70.0,  34, 24, 2.2, "flat"),   # long lead time + low
    ("BT-TAN-8", "Tan Ankle Boots (8)",      "Footwear",   "S3", 30.0, 95.0,  50, 12, 0.0, "dead"),   # DEAD stock
    ("SC-LIN-OS", "Linen Scarf",             "Accessories","S4",  5.0, 22.0,  55, 40, 1.0, "rising"), # TRENDING
    ("BG-CNV-OS", "Canvas Tote Bag",         "Accessories","S4",  4.0, 16.0,  90, 40, 2.0, "flat"),
    ("CP-BLK-OS", "Black Baseball Cap",      "Accessories","S4",  3.5, 14.0,  70, 50, 1.5, "flat"),
]
inventory = pd.DataFrame(products, columns=[
    "sku", "product_name", "category", "supplier_id", "unit_cost",
    "unit_price", "stock_on_hand", "min_order_qty", "base_demand", "trend",
])

# ---------------------------------------------------------------- sales
rows = []
for day_offset in range(DAYS):
    d = END_DATE - timedelta(days=DAYS - 1 - day_offset)
    weekend_boost = 1.4 if d.weekday() >= 5 else 1.0  # Sat/Sun sell more

    for p in inventory.itertuples():
        if p.trend == "dead":
            # sold normally until ~60 days ago, then nothing
            demand = 1.5 if day_offset < 30 else 0.0
        elif p.trend == "rising":
            # demand ramps up gently over the last 30 days: 1.0 -> ~5
            demand = p.base_demand + max(0, day_offset - 60) * 0.14
        else:
            demand = p.base_demand

        # Poisson = realistic randomness for "how many sales happened today"
        units = int(rng.poisson(demand * weekend_boost))
        rows.append((d.isoformat(), p.sku, units))

sales = pd.DataFrame(rows, columns=["date", "sku", "units_sold"])

# ---------------------------------------------------------------- save
# base_demand/trend are our secret "answer key", so the agent never sees them.
answer_key = inventory[["sku", "base_demand", "trend"]]
inventory = inventory.drop(columns=["base_demand", "trend"])

# Each DataFrame becomes a table. if_exists="replace" rebuilds it from scratch.
with closing(sqlite3.connect(config.DB_PATH)) as conn:
    suppliers.to_sql("suppliers", conn, if_exists="replace", index=False)
    inventory.to_sql("inventory", conn, if_exists="replace", index=False)
    sales.to_sql("sales", conn, if_exists="replace", index=False)
    answer_key.to_sql("answer_key", conn, if_exists="replace", index=False),
    conn.execute("DROP TABLE IF EXISTS open_orders")   # fresh data = nothing is on the way
    # An INDEX is like the index at the back of a book: it lets the database
    # find one product's sales quickly instead of reading every row.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sales_sku_date ON sales (sku, date)")
    conn.commit()

print(f"Database      : {config.DB_PATH}")
print(f"suppliers     : {len(suppliers)} rows")
print(f"inventory     : {len(inventory)} rows")
print(f"sales         : {len(sales)} rows  ({DAYS} days x {len(inventory)} products)")
print(f"Sales range   : {sales['date'].min()} to {sales['date'].max()}")