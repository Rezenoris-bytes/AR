"""WhatsApp webhook payloads -> delivery statuses + inbound customer messages (per org)."""
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit import audit
from app.db import new_session, tenant_session
from app.models import Customer, Interaction, Invoice
from app.services.whatsapp import PROVIDER

STATUS_RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}
STOP_WORDS = {"stop", "unsubscribe", "opt out", "optout", "band karo", "बंद करो", "बंद"}


def resolve_org(phone_number_id: str) -> uuid.UUID | None:
    with new_session() as s:  # no tenant context yet: the SECURITY DEFINER resolver returns only the org id
        return s.scalar(text("SELECT resolve_org_by_integration(:p, :e)"), {"p": PROVIDER, "e": phone_number_id})


def apply_status(db: Session, org_id: uuid.UUID, st: dict) -> bool:
    it = db.scalar(select(Interaction).where(Interaction.org_id == org_id, Interaction.external_id == st.get("id"),
                                             Interaction.direction == "out"))
    if it is None:
        return False
    new = st.get("status")
    if new == "failed":
        if it.status != "read":
            errs = st.get("errors") or [{}]
            it.status, it.meta = "failed", {**it.meta, "error": errs[0].get("title") or errs[0].get("message"),
                                            "error_code": errs[0].get("code")}
    elif new in STATUS_RANK and STATUS_RANK[new] > STATUS_RANK.get(it.status, -1):
        it.status = new
        it.meta = {**it.meta, f"{new}_at": st.get("timestamp")}
    return True


def _message_text(m: dict) -> str:
    t = m.get("type")
    if t == "text":
        return m.get("text", {}).get("body", "")
    if t == "button":
        return m.get("button", {}).get("text", "")
    if t == "interactive":
        i = m.get("interactive", {})
        return (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
    return f"[{t} message]"


def target_invoice(db: Session, org_id: uuid.UUID, customer_id: uuid.UUID) -> uuid.UUID | None:
    """The invoice the customer is most likely replying about: the last one we reminded, else oldest open."""
    last = db.scalar(select(Interaction.invoice_id).where(
        Interaction.org_id == org_id, Interaction.customer_id == customer_id, Interaction.direction == "out",
        Interaction.invoice_id.is_not(None)).order_by(Interaction.created_at.desc()).limit(1))
    if last:
        inv = db.get(Invoice, last)
        if inv and inv.status in ("pending", "partially_paid", "disputed"):
            return last
    return db.scalar(select(Invoice.id).where(
        Invoice.org_id == org_id, Invoice.customer_id == customer_id,
        Invoice.status.in_(("pending", "partially_paid", "disputed"))).order_by(Invoice.due_date).limit(1))


def record_inbound(db: Session, org_id: uuid.UUID, m: dict, contact_name: str | None) -> uuid.UUID | None:
    wamid = m.get("id")
    if wamid and db.scalar(select(Interaction.id).where(Interaction.org_id == org_id,
                                                        Interaction.external_id == wamid)):
        return None  # Meta retries webhooks: idempotent
    phone = "+" + str(m.get("from", "")).lstrip("+")
    cust = db.scalar(select(Customer).where(Customer.org_id == org_id, Customer.phone_e164 == phone).limit(1))
    if cust is None:
        audit(db, org_id=org_id, user_id=None, action="inbound_unknown_number", entity="whatsapp",
              entity_id=phone[-4:], after={"name": contact_name})  # only last 4 digits logged
        return None
    body = _message_text(m)
    it = Interaction(org_id=org_id, customer_id=cust.id, invoice_id=target_invoice(db, org_id, cust.id),
                     channel="whatsapp", direction="in", content=body[:4000], status="received",
                     external_id=wamid, meta={"wa_timestamp": m.get("timestamp"), "type": m.get("type")})
    db.add(it)
    if body.strip().lower() in STOP_WORDS and cust.whatsapp_opt_in:
        cust.whatsapp_opt_in = False
        cust.opt_in_source = "opted_out_via_whatsapp"
        it.meta = {**it.meta, "opt_out": True}
        audit(db, org_id=org_id, user_id=None, action="opt_out", entity="customer", entity_id=cust.id,
              after={"at": datetime.now(UTC).isoformat()})
    db.flush()
    return it.id


def handle_payload(payload: dict) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Returns (org_id, inbound interaction id) pairs to classify."""
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value") or {}
            pnid = (value.get("metadata") or {}).get("phone_number_id")
            if not pnid:
                continue
            org_id = resolve_org(str(pnid))
            if org_id is None:
                continue  # number not connected to any org: ignore
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts", [])}
            with tenant_session(org_id) as db:
                for st in value.get("statuses", []):
                    apply_status(db, org_id, st)
                for m in value.get("messages", []):
                    iid = record_inbound(db, org_id, m, names.get(m.get("from")))
                    if iid:
                        out.append((org_id, iid))
    return out
