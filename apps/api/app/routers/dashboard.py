"""Dashboard numbers and the customer timeline. All sums in integer paise, computed in SQL or exact ints."""

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from app.deps import Viewer
from app.models import Customer, Dispute, Interaction, Invoice, Note, Payment, Promise, User
from app.money import aging, bucket_labels, outstanding
from app.services.clock import now_utc, org_today, org_tz
from app.services.custom import definitions, values_of
from app.services.reminders import settings_for

router = APIRouter(tags=["dashboard"])
OPEN = ("pending", "partially_paid", "disputed")


class Cards(BaseModel):
    outstanding_paise: int
    overdue_paise: int
    collected_this_month_paise: int
    promises_due_this_week_paise: int
    promises_due_this_week: int
    open_invoices: int
    overdue_invoices: int
    open_disputes: int
    inbox: int


class Bucket(BaseModel):
    key: str
    label: str
    amount_paise: int
    invoices: int


class TopOverdue(BaseModel):
    invoice_id: uuid.UUID
    invoice_number: str
    customer_id: uuid.UUID
    customer_name: str
    due_date: date
    days_overdue: int
    outstanding_paise: int
    status: str


class Activity(BaseModel):
    reminders_sent_7d: int
    replies_7d: int
    delivered_7d: int
    failed_7d: int


class DashboardOut(BaseModel):
    today: date
    cards: Cards
    aging: list[Bucket]
    top_overdue: list[TopOverdue]
    activity: Activity


def _label(key: str) -> str:
    if key == "current":
        return "Not due"
    a, _, b = key.partition("_")
    return f"{a}+ days" if b == "plus" else f"{a}–{b} days"


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(t: Viewer) -> DashboardOut:
    db, org = t.db, t.org_id
    today = org_today(db, org)
    s = settings_for(db, org)
    bounds = s.aging_buckets or [30, 60, 90]

    rows = db.execute(
        select(Invoice.due_date, Invoice.amount_paise, Invoice.amount_paid_paise).where(
            Invoice.org_id == org, Invoice.status.in_(OPEN), Invoice.amount_paid_paise < Invoice.amount_paise
        )
    ).all()
    buckets = aging([(d, a, p) for d, a, p in rows], today, bounds)
    counts = dict.fromkeys(bucket_labels(bounds), 0)
    from app.money import aging_bucket

    for d, _, _ in rows:
        counts[aging_bucket(d, today, bounds)] += 1
    total = sum(outstanding(a, p) for _, a, p in rows)
    overdue = sum(outstanding(a, p) for d, a, p in rows if d < today)

    tz = org_tz(db, org)
    month_start = datetime(today.year, today.month, 1, tzinfo=tz)
    collected = (
        db.scalar(
            select(func.coalesce(func.sum(Payment.amount_paise), 0)).where(
                Payment.org_id == org, Payment.paid_at >= month_start
            )
        )
        or 0
    )
    week_end = today + timedelta(days=(6 - today.weekday()))
    prom = db.execute(
        select(Promise.amount_paise, Invoice.amount_paise, Invoice.amount_paid_paise)
        .join(Invoice, Invoice.id == Promise.invoice_id)
        .where(Promise.org_id == org, Promise.status == "open", Promise.promised_date.between(today, week_end))
    ).all()
    prom_amt = sum(min(pa, outstanding(a, p)) if pa else outstanding(a, p) for pa, a, p in prom)

    top = db.execute(
        select(Invoice, Customer.name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.org_id == org,
            Invoice.status.in_(OPEN),
            Invoice.due_date < today,
            Invoice.amount_paid_paise < Invoice.amount_paise,
        )
        .order_by((Invoice.amount_paise - Invoice.amount_paid_paise).desc())
        .limit(10)
    ).all()
    since = now_utc() - timedelta(days=7)

    def n(*conds):
        return db.scalar(select(func.count()).select_from(Interaction).where(Interaction.org_id == org, *conds))

    return DashboardOut(
        today=today,
        cards=Cards(
            outstanding_paise=total,
            overdue_paise=overdue,
            collected_this_month_paise=collected,
            promises_due_this_week_paise=prom_amt,
            promises_due_this_week=len(prom),
            open_invoices=len(rows),
            overdue_invoices=sum(1 for d, _, _ in rows if d < today),
            open_disputes=db.scalar(
                select(func.count()).select_from(Dispute).where(Dispute.org_id == org, Dispute.status == "open")
            ),
            inbox=n(Interaction.needs_human.is_(True)),
        ),
        aging=[Bucket(key=k, label=_label(k), amount_paise=v, invoices=counts[k]) for k, v in buckets.items()],
        top_overdue=[
            TopOverdue(
                invoice_id=i.id,
                invoice_number=i.number,
                customer_id=i.customer_id,
                customer_name=name,
                due_date=i.due_date,
                days_overdue=(today - i.due_date).days,
                outstanding_paise=outstanding(i.amount_paise, i.amount_paid_paise),
                status=i.status,
            )
            for i, name in top
        ],
        activity=Activity(
            reminders_sent_7d=n(
                Interaction.direction == "out",
                Interaction.created_at >= since,
                Interaction.status.in_(("sent", "delivered", "read")),
            ),
            replies_7d=n(Interaction.direction == "in", Interaction.created_at >= since),
            delivered_7d=n(
                Interaction.direction == "out",
                Interaction.created_at >= since,
                Interaction.status.in_(("delivered", "read")),
            ),
            failed_7d=n(
                Interaction.direction == "out", Interaction.created_at >= since, Interaction.status == "failed"
            ),
        ),
    )


# ---------------------------------------------------------------- customer timeline
class TimelineEvent(BaseModel):
    at: datetime
    kind: str  # message_out | message_in | note | payment | promise | dispute
    title: str
    body: str | None = None
    status: str | None = None
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None
    amount_paise: int | None = None
    meta: dict = {}


class CustomerSummary(BaseModel):
    customer_id: uuid.UUID
    name: str
    outstanding_paise: int
    overdue_paise: int
    open_invoices: int
    paid_paise_90d: int
    timeline: list[TimelineEvent]


@router.get("/customers/{customer_id}/timeline", response_model=CustomerSummary)
def customer_timeline(customer_id: uuid.UUID, t: Viewer, limit: int = 200) -> CustomerSummary:
    db, org = t.db, t.org_id
    cust = db.scalar(select(Customer).where(Customer.id == customer_id, Customer.org_id == org))
    if cust is None:
        raise HTTPException(404, "Customer not found")
    today = org_today(db, org)
    invs = {i.id: i for i in db.scalars(select(Invoice).where(Invoice.org_id == org, Invoice.customer_id == cust.id))}
    num = lambda iid: invs[iid].number if iid in invs else None  # noqa: E731
    open_ = [i for i in invs.values() if i.status in OPEN and i.amount_paid_paise < i.amount_paise]
    ev: list[TimelineEvent] = []
    for it in db.scalars(
        select(Interaction)
        .where(Interaction.org_id == org, Interaction.customer_id == cust.id)
        .order_by(Interaction.created_at.desc())
        .limit(limit)
    ):
        title = (
            f"Reminder ({it.template_name})"
            if it.direction == "out" and it.template_name
            else "Message sent"
            if it.direction == "out"
            else f"Customer replied{f' · {it.intent}' if it.intent else ''}"
        )
        ev.append(
            TimelineEvent(
                at=it.created_at,
                kind=f"message_{it.direction}",
                title=title,
                body=it.content,
                status=it.status,
                invoice_id=it.invoice_id,
                invoice_number=num(it.invoice_id),
                meta={k: it.meta.get(k) for k in ("reason", "error", "actions") if it.meta.get(k)},
            )
        )
    for n, email in db.execute(
        select(Note, User.email)
        .outerjoin(User, User.id == Note.user_id)
        .where(Note.org_id == org, Note.customer_id == cust.id)
        .order_by(Note.created_at.desc())
        .limit(limit)
    ):
        ev.append(
            TimelineEvent(
                at=n.created_at,
                kind="note",
                title=f"Note by {email or 'someone'}",
                body=n.body,
                invoice_id=n.invoice_id,
                invoice_number=num(n.invoice_id),
            )
        )
    paid_90 = 0
    for p in db.scalars(
        select(Payment)
        .where(Payment.org_id == org, Payment.customer_id == cust.id)
        .order_by(Payment.paid_at.desc())
        .limit(limit)
    ):
        if p.paid_at >= now_utc() - timedelta(days=90):
            paid_90 += p.amount_paise
        ev.append(
            TimelineEvent(
                at=p.paid_at,
                kind="payment",
                title=f"Payment ({p.source})",
                amount_paise=p.amount_paise,
                invoice_id=p.invoice_id,
                invoice_number=num(p.invoice_id),
                body=p.external_ref,
            )
        )
    if invs:
        for pr in db.scalars(select(Promise).where(Promise.org_id == org, Promise.invoice_id.in_(invs))):
            ev.append(
                TimelineEvent(
                    at=pr.created_at,
                    kind="promise",
                    title=f"Promised to pay by {pr.promised_date:%d/%m/%Y}",
                    status=pr.status,
                    amount_paise=pr.amount_paise,
                    invoice_id=pr.invoice_id,
                    invoice_number=num(pr.invoice_id),
                )
            )
        for d in db.scalars(select(Dispute).where(Dispute.org_id == org, Dispute.invoice_id.in_(invs))):
            ev.append(
                TimelineEvent(
                    at=d.created_at,
                    kind="dispute",
                    title="Dispute raised",
                    body=d.reason,
                    status=d.status,
                    invoice_id=d.invoice_id,
                    invoice_number=num(d.invoice_id),
                    meta={"resolution": d.resolution} if d.resolution else {},
                )
            )
    ev.sort(key=lambda e: e.at, reverse=True)
    return CustomerSummary(
        customer_id=cust.id,
        name=cust.name,
        outstanding_paise=sum(outstanding(i.amount_paise, i.amount_paid_paise) for i in open_),
        overdue_paise=sum(outstanding(i.amount_paise, i.amount_paid_paise) for i in open_ if i.due_date < today),
        open_invoices=len(open_),
        paid_paise_90d=paid_90,
        timeline=ev[:limit],
    )


class BreakdownRow(BaseModel):
    value: str | None  # None = field not set
    outstanding_paise: int
    overdue_paise: int
    invoices: int
    customers: int


class BreakdownOut(BaseModel):
    entity: str
    field: str
    label: str
    multi_valued: bool  # tags: one invoice can sit in several rows, so rows can add up to more than the total
    total_outstanding_paise: int
    rows: list[BreakdownRow]


@router.get("/dashboard/breakdown", response_model=BreakdownOut)
def breakdown(t: Viewer, field: str, entity: str = "customer") -> BreakdownOut:
    """Open receivables grouped by one custom field (e.g. customer Region, or invoice Salesperson)."""
    if entity not in ("customer", "invoice"):
        raise HTTPException(422, "entity must be customer or invoice")
    defs = definitions(t.db, t.org_id, entity)
    f = defs.get(field)
    if f is None:
        raise HTTPException(404, "No such custom field")
    today = org_today(t.db, t.org_id)
    col = Customer.custom if entity == "customer" else Invoice.custom
    rows = t.db.execute(
        select(Invoice.customer_id, Invoice.amount_paise, Invoice.amount_paid_paise, Invoice.due_date, col[field])
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(Invoice.org_id == t.org_id, Invoice.status.in_(OPEN), Invoice.amount_paid_paise < Invoice.amount_paise)
    ).all()
    groups: dict[str | None, dict] = {}
    total = 0
    for cust, amt, paid, due, stored in rows:
        owed = outstanding(amt, paid)
        total += owed
        keys = values_of(f, stored) or [None]
        for k in keys:
            g = groups.setdefault(k, {"o": 0, "d": 0, "n": 0, "c": set()})
            g["o"] += owed
            g["d"] += owed if due < today else 0
            g["n"] += 1
            g["c"].add(cust)
    out = [BreakdownRow(value=k, outstanding_paise=g["o"], overdue_paise=g["d"], invoices=g["n"], customers=len(g["c"]))
           for k, g in groups.items()]
    out.sort(key=lambda r: (r.value is None, -r.outstanding_paise))
    return BreakdownOut(entity=entity, field=field, label=f.label, multi_valued=f.type == "tags",
                        total_outstanding_paise=total, rows=out)
