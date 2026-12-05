"""Promise-to-pay lifecycle: kept when the invoice is paid, missed when the date passes unpaid."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.models import Invoice, Promise
from app.services.clock import org_today


def mark_missed(db: Session, org_id: uuid.UUID) -> dict:
    today = org_today(db, org_id)
    kept = missed = 0
    rows = db.execute(select(Promise, Invoice).join(Invoice, Invoice.id == Promise.invoice_id)
                      .where(Promise.org_id == org_id, Promise.status == "open")).all()
    for p, inv in rows:
        if inv.amount_paid_paise >= inv.amount_paise or inv.status == "paid":
            p.status = "kept"
            kept += 1
        elif p.promised_date < today:
            p.status = "missed"  # reminders resume automatically: no open promise blocks them any more
            missed += 1
            audit(db, org_id=org_id, user_id=None, action="promise_missed", entity="invoice", entity_id=inv.id,
                  after={"promised_date": str(p.promised_date)})
    return {"kept": kept, "missed": missed}
