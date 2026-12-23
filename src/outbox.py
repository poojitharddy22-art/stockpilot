"""
outbox.py - drafts, approval and "sending".

The agent can only PROPOSE orders (save_drafts). Only a human decision
(approve / reject) moves a draft out of the pending folder.

    outbox/pending/    drafts waiting for a human
    outbox/sent/       approved (the "send" is simulated, see approve())
    outbox/rejected/   rejected by the human
"""
import json
from datetime import datetime

from src import config, open_orders
from src.audit import log_event

PENDING = config.OUTBOX_DIR / "pending"
SENT = config.OUTBOX_DIR / "sent"
REJECTED = config.OUTBOX_DIR / "rejected"
for _folder in (PENDING, SENT, REJECTED):
    _folder.mkdir(parents=True, exist_ok=True)


def render_email(order: dict) -> str:
    """
    Build the supplier email from a drafted order. This is a plain template,
    so the wording and numbers are always exact (no AI involved).
    """
    first_name = order["contact_name"].split()[0]
    rows = []
    for line in order["lines"]:
        rows.append(
            f"  {line['sku']:<11} {line['product_name']:<28} {line['quantity']:>5} "
            f"{'$' + format(line['unit_cost'], '.2f'):>10} {'$' + format(line['line_total'], ',.2f'):>12}"
        )
    header = f"  {'SKU':<11} {'Product':<28} {'Qty':>5} {'Unit cost':>10} {'Line total':>12}"
    return (
        f"To: {order['contact_name']} <{order['supplier_email']}>\n"
        f"Subject: Purchase order request from {config.SHOP_NAME}\n\n"
        f"Dear {first_name},\n\n"
        f"We would like to place the following order with {order['supplier_name']}:\n\n"
        f"{header}\n" + "\n".join(rows) + "\n\n"
        f"  Order total: ${order['order_total']:,.2f}\n\n"
        f"Please confirm availability and the expected delivery date. Your usual lead "
        f"time is {order['lead_time_days']} days, and we would appreciate delivery within that window.\n\n"
        f"Kind regards,\n{config.SHOP_NAME}\n"
    )


def save_drafts(drafts: list) -> list:
    """
    Save each drafted order as a PENDING file pair (.json data + .txt email).

    A new run REPLACES all older pending drafts: stock and orders have changed
    since they were written, so a leftover draft could order something twice.
    """
    fresh = {order["supplier_id"] for order in drafts}
    for old in sorted(PENDING.glob("*.json")):
        if old.stem not in fresh:
            old.unlink()
            (PENDING / f"{old.stem}.txt").unlink(missing_ok=True)
            log_event("draft_superseded", supplier_id=old.stem)

    saved = []
    for order in drafts:
        sid = order["supplier_id"]
        json_path, txt_path = PENDING / f"{sid}.json", PENDING / f"{sid}.txt"
        replaced = json_path.exists()  # one pending draft per supplier: newest wins

        record = {
            "status": "pending",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "needs_extra_approval": order["order_total"] > config.ORDER_APPROVAL_LIMIT,
            "order": order,
        }
        json_path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
        txt_path.write_text(render_email(order), encoding="utf-8")
        log_event("draft_saved", supplier_id=sid, total=order["order_total"],
                  needs_extra_approval=record["needs_extra_approval"], replaced_existing=replaced)
        saved.append(record)
    return saved


def list_pending() -> list:
    """All drafts still waiting for a human decision."""
    records = []
    for path in sorted(PENDING.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        record["email"] = (PENDING / f"{path.stem}.txt").read_text(encoding="utf-8")
        records.append(record)
    return records


def _finish(supplier_id: str, folder, status: str, **extra) -> dict:
    """Move a pending draft into `folder` and stamp it with the decision."""
    json_path, txt_path = PENDING / f"{supplier_id}.json", PENDING / f"{supplier_id}.txt"
    if not json_path.exists():
        raise FileNotFoundError(f"No pending draft for {supplier_id}")

    now = datetime.now()
    record = json.loads(json_path.read_text(encoding="utf-8"))
    record.update(status=status, decided_at=now.isoformat(timespec="seconds"), decided_by="human", **extra)

    stem = f"{now:%Y%m%d-%H%M%S}_{supplier_id}"
    (folder / f"{stem}.json").write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    (folder / f"{stem}.txt").write_text(txt_path.read_text(encoding="utf-8"), encoding="utf-8")
    json_path.unlink()
    txt_path.unlink()
    return record


def approve(supplier_id: str) -> dict:
    """
    A human approved this order. In a real deployment THIS is the one place an
    email would actually be sent (SMTP / Gmail API). Here we simulate it by
    filing the email in outbox/sent/.
    """
    record = _finish(supplier_id, SENT, "approved")
    # Remember it as "on the way", so the next stock check doesn't order it again.
    # (order_ref matches the name of the file filed in outbox/sent/)
    order_ref = f"{datetime.fromisoformat(record['decided_at']):%Y%m%d-%H%M%S}_{supplier_id}"
    open_orders.record_order(record["order"], order_ref, record["decided_at"])
    log_event("order_approved", supplier_id=supplier_id, total=record["order"]["order_total"],
              order_ref=order_ref)
    return record


def reject(supplier_id: str, reason: str = "") -> dict:
    """A human rejected this order. Nothing is sent."""
    record = _finish(supplier_id, REJECTED, "rejected", reason=reason)
    log_event("order_rejected", supplier_id=supplier_id, total=record["order"]["order_total"], reason=reason)
    return record