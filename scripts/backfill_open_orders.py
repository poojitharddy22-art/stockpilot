"""
backfill_open_orders.py - one-time catch-up.

Orders you approved BEFORE we added "on order" tracking are filed in outbox/sent/
but the database doesn't know they are on the way. This reads those files and
records them, so StockPilot stops proposing them again.

Run once:  python scripts/backfill_open_orders.py
(Safe to run twice: an order that is already recorded is skipped.)
Afterwards, use the Stock overview tab to mark each one received when it arrives.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import open_orders, outbox

files = sorted(outbox.SENT.glob("*.json"))
if not files:
    print("No approved orders found in outbox/sent/. Nothing to do.")
for path in files:
    rec = json.loads(path.read_text(encoding="utf-8"))
    n = open_orders.record_order(rec["order"], path.stem, rec["decided_at"])
    name = rec["order"]["supplier_name"]
    print(f"{path.stem}: {name} - {'recorded ' + str(n) + ' line(s)' if n else 'already recorded, skipped'}")