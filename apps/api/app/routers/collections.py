"""Human side of collections: inbox, promises, disputes, manual payments."""

import uuid
from datetime import date, datetime, time

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.audit import audit
from app.deps import Member, Viewer
from app.models import Customer, Dispute, Interaction, Invoice, Payment, Promise
from app.money import apply_payment
from app.schemas import Page
from app.services.clock import now_utc, org_today, org_tz
from app.services.replies import (
    SERVICE_WINDOW,
    create_promise,
    open_dispute,
    queue_free_form,
    within_service_window,
)

router = APIRouter(tags=["collections"])


# ---------------------------------------------------------------- inbox
class InboxItem(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str
    customer_phone: str | None
    invoice_id: uuid.UUID | None
    invoice_number: str | None
    content: str | None
    intent: str | None
    intent_confidence: float | None
    ai_reason: str | None
    actions: list[str] = []
    created_at: datetime
    can_reply_free_form: bool


class ResolveIn(BaseModel):
    action: str = Field(pattern=r"^(promise|dispute|paid|reply|dismiss)$")
    promised_date: date | None = None
    amount_paise: int | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=2000)
    reply_text: str | None = Field(default=None, max_length=4096)
    reference: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _need(self):
        if self.action == "promise" and not self.promised_date:
            raise ValueError("promised_date is required")
        if self.action == "paid" and not self.amount_paise:
            raise ValueError("amount_paise is required")
        if self.action == "reply" and not (self.reply_text or "").strip():
            raise ValueError("reply_text is required")
        return self


@router.get("/inbox", response_model=Page[InboxItem])
def inbox(t: Viewer, limit: int = Query(50, le=200), offset: int = 0) -> Page[InboxItem]:
    stmt = (
        select(Interaction, Customer.name, Customer.phone_e164, Invoice.number)
        .join(Customer, Customer.id == Interaction.customer_id)
        .outerjoin(Invoice, Invoice.id == Interaction.invoice_id)
        .where(Interaction.org_id == t.org_id, Interaction.needs_human.is_(True))
    )
    total = t.db.scalar(select(func.count()).select_from(stmt.subquery()))
    now = now_utc()
    items = []
    for it, name, phone, num in t.db.execute(stmt.order_by(Interaction.created_at.desc()).limit(limit).offset(offset)):
        ai = it.meta.get("ai") if isinstance(it.meta.get("ai"), dict) else {}
        items.append(
            InboxItem(
                id=it.id,
                customer_id=it.customer_id,
                customer_name=name,
                customer_phone=phone,
                invoice_id=it.invoice_id,
                invoice_number=num,
                content=it.content,
                intent=it.intent,
                intent_confidence=it.intent_confidence,
                ai_reason=ai.get("reason") or (it.meta.get("ai") if isinstance(it.meta.get("ai"), str) else None),
                actions=it.meta.get("actions", []),
                created_at=it.created_at,
                can_reply_free_form=it.direction == "in" and now - it.created_at < SERVICE_WINDOW,
            )
        )
    return Page(items=items, total=total)


def _record_payment(
    t, inv: Invoice, amount: int, reference: str | None, source="manual", paid_at: datetime | None = None
) -> Payment:
    if reference and t.db.scalar(
        select(Payment.id).where(Payment.org_id == t.org_id, Payment.source == source,
                                 Payment.external_ref == reference)
    ):
        raise HTTPException(409, f"A payment with reference {reference!r} is already recorded")
    before = {"amount_paid_paise": inv.amount_paid_paise, "status": inv.status}
    res = apply_payment(inv.amount_paise, inv.amount_paid_paise, amount, inv.status)
    inv.amount_paid_paise, inv.status = res.amount_paid_paise, res.status
    p = Payment(
        org_id=t.org_id,
        invoice_id=inv.id,
        customer_id=inv.customer_id,
        amount_paise=amount,
        paid_at=paid_at or now_utc(),
        source=source,
        external_ref=reference,
        raw={"applied_paise": res.applied_paise, "excess_paise": res.excess_paise, "by": str(t.user_id)},
    )
    t.db.add(p)
    for pr in t.db.scalars(select(Promise).where(Promise.invoice_id == inv.id, Promise.status == "open")):
        if res.status == "paid":
            pr.status = "kept"
    audit(
        t.db,
        org_id=t.org_id,
        user_id=t.user_id,
        action="payment",
        entity="invoice",
        entity_id=inv.id,
        before=before,
        after={
            "amount_paid_paise": inv.amount_paid_paise,
            "status": inv.status,
            "payment_paise": amount,
            "excess_paise": res.excess_paise,
            "reference": reference,
        },
    )
    return p


@router.post("/inbox/{interaction_id}/resolve", response_model=InboxItem | None)
def resolve(interaction_id: uuid.UUID, body: ResolveIn, t: Member) -> None:
    it = t.db.scalar(select(Interaction).where(Interaction.id == interaction_id, Interaction.org_id == t.org_id))
    if it is None:
        raise HTTPException(404, "Message not found")
    inv = t.db.get(Invoice, it.invoice_id) if it.invoice_id else None
    if body.action in ("promise", "dispute", "paid") and inv is None:
        raise HTTPException(422, "This message is not linked to an invoice")
    if body.action == "promise":
        if body.promised_date < org_today(t.db, t.org_id):
            raise HTTPException(422, "Promised date is in the past")
        create_promise(t.db, t.org_id, inv, body.promised_date, body.amount_paise, it.id, t.user_id)
    elif body.action == "dispute":
        if inv.status != "disputed":
            open_dispute(t.db, t.org_id, inv, body.reason, it.id, t.user_id)
    elif body.action == "paid":
        _record_payment(t, inv, body.amount_paise, body.reference)
        inv.paused_until = None
    elif body.action == "reply":
        if not within_service_window(t.db, t.org_id, it.customer_id, now_utc()):
            raise HTTPException(
                409, "More than 24 hours since the customer's last message: WhatsApp allows only approved templates now"
            )
        out = queue_free_form(
            t.db, t.org_id, it.customer_id, it.invoice_id, body.reply_text.strip(), None, "manual reply"
        )
        if out is None:
            raise HTTPException(409, "Messaging is turned off in Settings")
        out.meta = {**out.meta, "by": str(t.user_id)}
        t.db.flush()
        if out.status == "queued":
            from app.worker import send_message

            t.db.commit()
            send_message.delay(org_id=str(t.org_id), interaction_id=str(out.id))
    it.needs_human = False
    it.meta = {**it.meta, "resolved_by": str(t.user_id), "resolution": body.action}
    audit(
        t.db,
        org_id=t.org_id,
        user_id=t.user_id,
        action=f"inbox_{body.action}",
        entity="interaction",
        entity_id=it.id,
        after=body.model_dump(mode="json", exclude_none=True),
    )
    return None


# ---------------------------------------------------------------- payments
class PaymentIn(BaseModel):
    amount_paise: int = Field(gt=0)
    paid_on: date | None = None
    reference: str | None = Field(default=None, max_length=100)


class PaymentOut(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID | None
    amount_paise: int
    paid_at: datetime
    source: str
    external_ref: str | None
    excess_paise: int = 0


@router.post("/invoices/{invoice_id}/payments", response_model=PaymentOut, status_code=201)
def add_payment(invoice_id: uuid.UUID, body: PaymentIn, t: Member) -> PaymentOut:
    inv = t.db.scalar(select(Invoice).where(Invoice.id == invoice_id, Invoice.org_id == t.org_id))
    if inv is None:
        raise HTTPException(404, "Invoice not found")
    if inv.status == "written_off":
        raise HTTPException(409, "Invoice is written off")
    paid_at = datetime.combine(body.paid_on, time(12), tzinfo=org_tz(t.db, t.org_id)) if body.paid_on else None
    p = _record_payment(t, inv, body.amount_paise, body.reference, paid_at=paid_at)
    t.db.flush()
    return PaymentOut(
        id=p.id,
        invoice_id=p.invoice_id,
        amount_paise=p.amount_paise,
        paid_at=p.paid_at,
        source=p.source,
        external_ref=p.external_ref,
        excess_paise=p.raw["excess_paise"],
    )


@router.get("/payments", response_model=list[PaymentOut])
def list_payments(t: Viewer, invoice_id: uuid.UUID | None = None, limit: int = Query(100, le=500)) -> list:
    stmt = select(Payment).where(Payment.org_id == t.org_id)
    if invoice_id:
        stmt = stmt.where(Payment.invoice_id == invoice_id)
    return [
        PaymentOut(
            id=p.id,
            invoice_id=p.invoice_id,
            amount_paise=p.amount_paise,
            paid_at=p.paid_at,
            source=p.source,
            external_ref=p.external_ref,
            excess_paise=(p.raw or {}).get("excess_paise", 0),
        )
        for p in t.db.scalars(stmt.order_by(Payment.paid_at.desc()).limit(limit))
    ]


# ---------------------------------------------------------------- promises & disputes
class PromiseOut(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    customer_name: str
    promised_date: date
    amount_paise: int | None
    outstanding_paise: int
    status: str
    created_at: datetime


class DisputeOut(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    customer_name: str
    reason: str | None
    status: str
    resolution: str | None
    outstanding_paise: int
    created_at: datetime


class DisputeResolveIn(BaseModel):
    resolution: str = Field(min_length=1, max_length=2000)
    invoice_status: str = Field(default="pending", pattern=r"^(pending|written_off)$")


@router.get("/promises", response_model=list[PromiseOut])
def list_promises(t: Viewer, status: str | None = "open", limit: int = Query(200, le=500)) -> list[PromiseOut]:
    stmt = (
        select(Promise, Invoice, Customer.name)
        .join(Invoice, Invoice.id == Promise.invoice_id)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(Promise.org_id == t.org_id)
    )
    if status:
        stmt = stmt.where(Promise.status == status)
    return [
        PromiseOut(
            id=p.id,
            invoice_id=i.id,
            invoice_number=i.number,
            customer_name=n,
            promised_date=p.promised_date,
            amount_paise=p.amount_paise,
            outstanding_paise=max(i.amount_paise - i.amount_paid_paise, 0),
            status=p.status,
            created_at=p.created_at,
        )
        for p, i, n in t.db.execute(stmt.order_by(Promise.promised_date).limit(limit))
    ]


@router.get("/disputes", response_model=list[DisputeOut])
def list_disputes(t: Viewer, status: str | None = "open", limit: int = Query(200, le=500)) -> list[DisputeOut]:
    stmt = (
        select(Dispute, Invoice, Customer.name)
        .join(Invoice, Invoice.id == Dispute.invoice_id)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(Dispute.org_id == t.org_id)
    )
    if status:
        stmt = stmt.where(Dispute.status == status)
    return [
        DisputeOut(
            id=d.id,
            invoice_id=i.id,
            invoice_number=i.number,
            customer_name=n,
            reason=d.reason,
            status=d.status,
            resolution=d.resolution,
            outstanding_paise=max(i.amount_paise - i.amount_paid_paise, 0),
            created_at=d.created_at,
        )
        for d, i, n in t.db.execute(stmt.order_by(Dispute.created_at.desc()).limit(limit))
    ]


@router.post("/disputes/{dispute_id}/resolve", status_code=204)
def resolve_dispute(dispute_id: uuid.UUID, body: DisputeResolveIn, t: Member) -> None:
    from app.money import status_for

    d = t.db.scalar(select(Dispute).where(Dispute.id == dispute_id, Dispute.org_id == t.org_id))
    if d is None:
        raise HTTPException(404, "Dispute not found")
    if d.status != "open":
        raise HTTPException(409, "Dispute already resolved")
    inv = t.db.get(Invoice, d.invoice_id)
    d.status, d.resolution, d.resolved_at = "resolved", body.resolution, now_utc()
    before = inv.status
    inv.status = (
        "written_off" if body.invoice_status == "written_off" else status_for(inv.amount_paise, inv.amount_paid_paise)
    )
    audit(
        t.db,
        org_id=t.org_id,
        user_id=t.user_id,
        action="dispute_resolved",
        entity="invoice",
        entity_id=inv.id,
        before={"status": before},
        after={"status": inv.status, "resolution": body.resolution},
    )
