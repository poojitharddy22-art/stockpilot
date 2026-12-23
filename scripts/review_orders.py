"""
review_orders.py - review drafts that are waiting in outbox/pending.
Run any time:  python scripts/review_orders.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.review_cli import review

review()