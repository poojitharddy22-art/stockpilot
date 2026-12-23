"""
audit.py - the action log.

Every important thing the system does is appended to logs/actions.jsonl,
one JSON object per line ("JSON Lines"). Nothing is ever edited or deleted,
so the file is a trustworthy history: who did what, and when.
"""
import json
from datetime import datetime

from src import config

LOG_FILE = config.LOGS_DIR / "actions.jsonl"


def log_event(event: str, **details) -> None:
    """Append one event to the log, e.g. log_event("order_approved", supplier_id="S1")."""
    record = {"time": datetime.now().isoformat(timespec="seconds"), "event": event, **details}
    # "a" = append: we only ever add to the end of the file
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")