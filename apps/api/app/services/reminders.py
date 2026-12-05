"""Reminder engine.

Every run (Beat, every 15 minutes) looks at each active rule: an invoice is due a reminder when
``due_date + offset_days`` (the *scheduled date*) falls within the last ``reminder_catchup_days``
days, so a reminder that fell on a Sunday or outside the send window still goes out the next
allowed time. The dedupe key ``{invoice}:{offset}:{scheduled date}`` (unique per org) makes every
run idempotent: one message per invoice per rule per scheduled date, whatever the number of runs.

Nothing is sent when: mode is off, outside the send window, Sunday (if skipped), the invoice is
paid / disputed / written off / paused, a promise to pay is still open, or the customer has no
WhatsApp opt-in or phone (recorded as ``skipped`` with the reason, so the UI can show why).
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    Customer,
    Interaction,
    Invoice,
    MessageTemplate,
    Organization,
    OrgSettings,
    Promise,
    ReminderRule,
)
from app.services.clock import now_utc
from app.services.templating import InvoiceContext, render

REMINDABLE = ("pending", "partially_paid")


@dataclass
class RunResult:
    mode: str
    ran: bool
    reason: str | None = None
    planned: int = 0
    queued: list[uuid.UUID] = field(default_factory=list)
    dry_run: int = 0
    skipped: int = 0
    duplicates: int = 0
    items: list[dict] = field(default_factory=list)


def settings_for(db: Session, org_id: uuid.UUID) -> OrgSettings:
    s = db.get(OrgSettings, org_id)
    if s is None:
        s = OrgSettings(org_id=org_id)
        db.add(s)
        db.flush()
        db.refresh(s)
    return s


def window_check(s: OrgSettings, now: datetime) -> str | None:
    """None if sending is allowed now, else the reason."""
    local = now.astimezone(ZoneInfo(s.timezone))
    if s.skip_sundays and local.weekday() == 6:
        return "Sunday (sending is skipped on Sundays)"
    if not (s.send_window_start <= local.time().replace(tzinfo=None) < s.send_window_end):
        return f"outside the send window {s.send_window_start:%H:%M}–{s.send_window_end:%H:%M} ({s.timezone})"
    return None


def pick_template(templates: dict[str, dict[str, MessageTemplate]], name: str, *langs: str) -> MessageTemplate | None:
    by_lang = templates.get(name) or {}
    for lang in langs:
        if lang in by_lang:
            return by_lang[lang]
    return next(iter(by_lang.values()), None)


def load_templates(db: Session, org_id: uuid.UUID) -> dict[str, dict[str, MessageTemplate]]:
    out: dict[str, dict[str, MessageTemplate]] = {}
    for t in db.scalars(select(MessageTemplate).where(MessageTemplate.org_id == org_id)):
        out.setdefault(t.name, {})[t.language] = t
    return out


def candidates(db: Session, org_id: uuid.UUID, today: date, catchup: int):
    """(invoice, customer, rule, scheduled_date) for every reminder due in [today-catchup, today]."""
    rules = db.scalars(
        select(ReminderRule).where(
            ReminderRule.org_id == org_id, ReminderRule.active.is_(True), ReminderRule.channel == "whatsapp"
        )
    ).all()
    open_promise = exists().where(
        Promise.invoice_id == Invoice.id, Promise.status == "open", Promise.promised_date >= today
    )
    best: dict[uuid.UUID, tuple] = {}
    superseded: list[tuple] = []
    for rule in rules:
        lo = today - timedelta(days=rule.offset_days + catchup)
        hi = today - timedelta(days=rule.offset_days)
        rows = db.execute(
            select(Invoice, Customer)
            .join(Customer, Customer.id == Invoice.customer_id)
            .where(
                Invoice.org_id == org_id,
                Invoice.status.in_(REMINDABLE),
                Invoice.amount_paid_paise < Invoice.amount_paise,
                Invoice.due_date.between(lo, hi),
                or_(Invoice.paused_until.is_(None), Invoice.paused_until < today),
                ~open_promise,
            )
        ).all()
        for inv, cust in rows:
            item = (inv, cust, rule, inv.due_date + timedelta(days=rule.offset_days))
            cur = best.get(inv.id)
            if cur is None or item[3] > cur[3]:
                if cur:
                    superseded.append(cur)
                best[inv.id] = item
            else:
                superseded.append(item)
    return list(best.values()), superseded


def dedupe_key(inv: Invoice, rule: ReminderRule, scheduled: date) -> str:
    return f"{inv.id}:{rule.offset_days}:{scheduled.isoformat()}"


def run_for_org(
    db: Session, org_id: uuid.UUID, now: datetime | None = None, force_window: bool = False, preview: bool = False
) -> RunResult:
    now = now or now_utc()
    s = settings_for(db, org_id)
    res = RunResult(mode=s.reminders_mode, ran=False)
    if s.reminders_mode == "off" and not preview:
        res.reason = "Reminders are turned off in Settings"
        return res
    blocked = window_check(s, now)
    if blocked and not (force_window or preview):
        res.reason = f"Not sending now: {blocked}"
        return res
    res.ran = True
    today = now.astimezone(ZoneInfo(s.timezone)).date()
    org = db.get(Organization, org_id)
    business = s.business_display_name or org.name
    templates = load_templates(db, org_id)
    due, superseded = candidates(db, org_id, today, get_settings().reminder_catchup_days)
    keys = [dedupe_key(i, r, d) for i, _, r, d in due + superseded]
    existing = (
        set(
            db.scalars(
                select(Interaction.dedupe_key).where(Interaction.org_id == org_id, Interaction.dedupe_key.in_(keys))
            )
        )
        if keys
        else set()
    )

    for inv, cust, rule, scheduled in sorted(due, key=lambda x: (x[1].name, x[0].number)):
        key = dedupe_key(inv, rule, scheduled)
        if key in existing:
            res.duplicates += 1
            continue
        res.planned += 1
        tpl = pick_template(templates, rule.template_name, cust.language, s.default_language, "en")
        reason = None
        if not cust.whatsapp_opt_in:
            reason = "customer has not opted in to WhatsApp"
        elif not cust.phone_e164:
            reason = "customer has no phone number"
        elif tpl is None:
            reason = f"no message template named {rule.template_name!r}"
        ctx = InvoiceContext(
            cust.name, inv.number, inv.amount_paise, inv.amount_paid_paise, inv.due_date, business, inv.payment_link_url
        ).as_dict(today)
        content = render(tpl.body, ctx) if tpl else None
        status = "skipped" if reason else ("dry_run" if s.reminders_mode != "live" or preview else "queued")
        item = {
            "invoice_id": str(inv.id),
            "invoice_number": inv.number,
            "customer": cust.name,
            "offset_days": rule.offset_days,
            "scheduled_for": scheduled.isoformat(),
            "status": status,
            "reason": reason,
            "content": content,
            "language": tpl.language if tpl else None,
        }
        res.items.append(item)
        if preview:
            continue
        meta = {
            "rule_offset": rule.offset_days,
            "scheduled_for": scheduled.isoformat(),
            "reason": reason,
            "language": tpl.language if tpl else None,
        }
        if tpl:
            meta |= {
                "wa_template": tpl.wa_template_name or tpl.name,
                "wa_language": tpl.wa_language_code or tpl.language,
                "params": [ctx.get(p, "") for p in (tpl.param_order or [])],
            }
        it = Interaction(
            org_id=org_id,
            customer_id=cust.id,
            invoice_id=inv.id,
            channel="whatsapp",
            direction="out",
            content=content,
            template_name=rule.template_name,
            status=status,
            dedupe_key=key,
            meta=meta,
        )
        try:
            with db.begin_nested():
                db.add(it)
        except IntegrityError:  # a concurrent run inserted it first
            res.duplicates += 1
            continue
        if status == "queued":
            res.queued.append(it.id)
        elif status == "dry_run":
            res.dry_run += 1
        else:
            res.skipped += 1
    return res


def still_sendable(db: Session, it: Interaction, today: date) -> str | None:
    inv = db.get(Invoice, it.invoice_id) if it.invoice_id else None
    cust = db.get(Customer, it.customer_id)
    if inv is None or inv.status not in REMINDABLE or inv.amount_paid_paise >= inv.amount_paise:
        return "invoice is no longer open"
    if inv.paused_until and inv.paused_until >= today:
        return "invoice reminders are paused"
    if db.scalar(
        select(Promise.id)
        .where(and_(Promise.invoice_id == inv.id, Promise.status == "open", Promise.promised_date >= today))
        .limit(1)
    ):
        return "customer promised to pay"
    if not cust.whatsapp_opt_in or not cust.phone_e164:
        return "customer opt-in or phone missing"
    return None
