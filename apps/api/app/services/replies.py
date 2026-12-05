"""Act on a classified customer reply. Low confidence or anything risky -> human inbox."""

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.models import Customer, Dispute, Interaction, Invoice, Organization, Promise
from app.money import format_inr, outstanding, to_paise
from app.services import ai
from app.services.clock import now_utc, org_today
from app.services.reminders import load_templates, pick_template, settings_for
from app.services.templating import InvoiceContext, render

MAX_PROMISE_DAYS = 90
SERVICE_WINDOW = timedelta(hours=24)


def within_service_window(db: Session, org_id: uuid.UUID, customer_id: uuid.UUID, now: datetime) -> bool:
    """WhatsApp allows free-form messages only within 24h of the customer's last message."""
    last = db.scalar(
        select(Interaction.created_at)
        .where(
            Interaction.org_id == org_id,
            Interaction.customer_id == customer_id,
            Interaction.direction == "in",
            Interaction.channel == "whatsapp",
        )
        .order_by(Interaction.created_at.desc())
        .limit(1)
    )
    return last is not None and now - last < SERVICE_WINDOW


def queue_free_form(
    db: Session,
    org_id: uuid.UUID,
    customer_id: uuid.UUID,
    invoice_id: uuid.UUID | None,
    body: str,
    template_name: str | None,
    reason: str,
) -> Interaction | None:
    s = settings_for(db, org_id)
    if s.reminders_mode == "off":
        return None
    status = "queued" if s.reminders_mode == "live" else "dry_run"
    it = Interaction(
        org_id=org_id,
        customer_id=customer_id,
        invoice_id=invoice_id,
        channel="whatsapp",
        direction="out",
        content=body,
        template_name=template_name,
        status=status,
        meta={"free_form": True, "reason": reason},
    )
    db.add(it)
    db.flush()
    return it


def _templated_reply(db, org_id, cust: Customer, inv: Invoice | None, name: str, today: date) -> str | None:
    s = settings_for(db, org_id)
    tpl = pick_template(load_templates(db, org_id), name, cust.language, s.default_language, "en")
    if tpl is None or inv is None:
        return None
    org = db.get(Organization, org_id)
    ctx = InvoiceContext(
        cust.name,
        inv.number,
        inv.amount_paise,
        inv.amount_paid_paise,
        inv.due_date,
        s.business_display_name or org.name,
        inv.payment_link_url,
    ).as_dict(today)
    return render(tpl.body, ctx)


def _parse_date(v: str | None) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def create_promise(
    db, org_id, inv: Invoice, when: date, amount_paise: int | None, interaction_id=None, user_id=None
) -> Promise:
    for p in db.scalars(select(Promise).where(Promise.invoice_id == inv.id, Promise.status == "open")):
        p.status = "cancelled"  # a newer promise replaces the old one
    p = Promise(
        org_id=org_id, invoice_id=inv.id, interaction_id=interaction_id, promised_date=when, amount_paise=amount_paise
    )
    db.add(p)
    audit(
        db,
        org_id=org_id,
        user_id=user_id,
        action="promise",
        entity="invoice",
        entity_id=inv.id,
        after={"promised_date": str(when), "amount_paise": amount_paise},
    )
    return p


def open_dispute(db, org_id, inv: Invoice, reason: str | None, interaction_id=None, user_id=None) -> Dispute:
    d = Dispute(org_id=org_id, invoice_id=inv.id, interaction_id=interaction_id, reason=reason)
    db.add(d)
    before = inv.status
    inv.status = "disputed"  # stops reminders until resolved
    audit(
        db,
        org_id=org_id,
        user_id=user_id,
        action="dispute",
        entity="invoice",
        entity_id=inv.id,
        before={"status": before},
        after={"status": "disputed", "reason": reason},
    )
    return d


def handle_reply(
    db: Session, org_id: uuid.UUID, interaction_id: uuid.UUID, classifier: ai.Classifier | None = None
) -> dict:
    it = db.get(Interaction, interaction_id)
    if it is None or it.direction != "in" or it.intent is not None:
        return {"skipped": True}
    s = settings_for(db, org_id)
    if not s.ai_enabled:
        it.needs_human, it.meta = True, {**it.meta, "ai": "disabled"}
        return {"needs_human": True}
    classifier = classifier or ai.get_classifier()
    if classifier is None:
        it.needs_human, it.meta = True, {**it.meta, "ai": "not configured"}
        return {"needs_human": True}
    if it.meta.get("opt_out"):
        it.intent, it.intent_confidence, it.needs_human = "other", 1.0, False
        return {"opt_out": True}

    today = org_today(db, org_id)
    cust = db.get(Customer, it.customer_id)
    inv = db.get(Invoice, it.invoice_id) if it.invoice_id else None
    ctx = ai.ReplyContext(
        message=it.content or "",
        today=today,
        invoice_number=inv.number if inv else None,
        outstanding=format_inr(outstanding(inv.amount_paise, inv.amount_paid_paise)) if inv else None,
        due_date=inv.due_date if inv else None,
    )
    try:
        c = classifier.classify(ctx)
    except ai.AIUnavailable as e:
        raise ConnectionError(str(e)) from e  # Celery retries; after that the message stays unclassified

    it.intent, it.intent_confidence = c.intent, c.confidence
    it.meta = {**it.meta, "ai": c.model_dump()}
    send: list[uuid.UUID] = []
    actions: list[str] = []
    human = c.confidence < s.ai_confidence_threshold or inv is None

    if not human:
        if c.intent == "promise":
            when = _parse_date(c.promised_date)
            amount = None
            if c.promised_amount:
                try:
                    amount = to_paise(c.promised_amount)
                except ValueError:
                    amount = None
            if when is None or when < today or when > today + timedelta(days=MAX_PROMISE_DAYS):
                human = True
            else:
                p = create_promise(db, org_id, inv, when, amount, interaction_id=it.id)
                db.flush()
                it.meta = {**it.meta, "promise_id": str(p.id)}
                actions.append("promise_recorded")
                if s.auto_reply:
                    body = _templated_reply(db, org_id, cust, inv, "reply_promise_ack", today)
                    if body:
                        out = queue_free_form(db, org_id, cust.id, inv.id, body, "reply_promise_ack", "promise ack")
                        if out and out.status == "queued":
                            send.append(out.id)
        elif c.intent == "dispute":
            open_dispute(db, org_id, inv, c.reason, interaction_id=it.id)
            actions.append("dispute_opened")
            human = True  # a person must look at every dispute
        elif c.intent == "paid_claim":
            pause = today + timedelta(days=3)
            if not inv.paused_until or inv.paused_until < pause:
                inv.paused_until = pause  # don't nag while someone verifies the payment
            actions.append("paused_for_verification")
            human = True
        elif c.intent == "question":
            if s.auto_reply and within_service_window(db, org_id, cust.id, now_utc()):
                body = _templated_reply(db, org_id, cust, inv, "reply_question", today)
                if body:
                    out = queue_free_form(db, org_id, cust.id, inv.id, body, "reply_question", "question auto-reply")
                    if out:
                        actions.append("auto_replied")
                        if out.status == "queued":
                            send.append(out.id)
            if "auto_replied" not in actions:
                human = True
        else:
            human = True

    it.needs_human = human
    it.meta = {**it.meta, "actions": actions}
    return {"intent": c.intent, "confidence": c.confidence, "needs_human": human, "actions": actions, "send": send}
