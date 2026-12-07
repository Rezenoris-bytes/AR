"""Follow-up tasks: "call Sharma Traders on Monday", assigned to someone, with Overdue / Today / Upcoming.

Dates are the organisation's local dates (Asia/Kolkata by default). Completing a task adds a remark to the
customer's timeline so the history stays in one place.
"""
import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import aliased

from app.audit import audit
from app.deps import Member, Viewer
from app.models import Customer, FollowUp, Invoice, Membership, Note, User
from app.schemas import FollowUpIn, FollowUpOut, FollowUpPatch, FollowUpSummary
from app.services.clock import org_today

router = APIRouter(prefix="/follow-ups", tags=["follow-ups"])


def _bucket(f: FollowUp, today: date) -> str:
    if f.done_at:
        return "done"
    if f.due_date < today:
        return "overdue"
    return "today" if f.due_date == today else "upcoming"


def _query():
    assignee = aliased(User)
    return (
        select(FollowUp, Customer.name, Invoice.number, assignee.email)
        .join(Customer, Customer.id == FollowUp.customer_id)
        .outerjoin(Invoice, Invoice.id == FollowUp.invoice_id)
        .outerjoin(assignee, assignee.id == FollowUp.assigned_to)
    )


def _out(row, today: date) -> FollowUpOut:
    f, cname, inum, email = row
    return FollowUpOut(
        id=f.id, customer_id=f.customer_id, customer_name=cname, invoice_id=f.invoice_id, invoice_number=inum,
        title=f.title, due_date=f.due_date, assigned_to=f.assigned_to, assignee_email=email,
        created_at=f.created_at, done_at=f.done_at, done_note=f.done_note, bucket=_bucket(f, today),
    )


def _one(t, follow_up_id: uuid.UUID) -> FollowUpOut:
    row = t.db.execute(_query().where(FollowUp.id == follow_up_id, FollowUp.org_id == t.org_id)).first()
    if row is None:
        raise HTTPException(404, "Follow-up not found")
    return _out(row, org_today(t.db, t.org_id))


def _check_assignee(t, user_id: uuid.UUID) -> None:
    ok = t.db.scalar(select(Membership.id).where(Membership.org_id == t.org_id, Membership.user_id == user_id))
    if ok is None:
        raise HTTPException(422, "Assign it to someone in your team")


@router.get("", response_model=list[FollowUpOut])
def list_follow_ups(
    t: Viewer,
    scope: str = Query("mine", pattern="^(mine|all)$"),
    status: str = Query("open", pattern="^(open|done|all)$"),
    customer_id: uuid.UUID | None = None,
    invoice_id: uuid.UUID | None = None,
    assigned_to: uuid.UUID | None = None,
    limit: int = Query(200, ge=1, le=1000),
) -> list[FollowUpOut]:
    stmt = _query().where(FollowUp.org_id == t.org_id)
    if customer_id or invoice_id:
        scope = "all"  # on a customer/invoice page show everyone's tasks
    if assigned_to:
        stmt = stmt.where(FollowUp.assigned_to == assigned_to)
    elif scope == "mine":
        stmt = stmt.where(FollowUp.assigned_to == t.user_id)
    if customer_id:
        stmt = stmt.where(FollowUp.customer_id == customer_id)
    if invoice_id:
        stmt = stmt.where(FollowUp.invoice_id == invoice_id)
    if status == "open":
        stmt = stmt.where(FollowUp.done_at.is_(None)).order_by(FollowUp.due_date, FollowUp.created_at)
    elif status == "done":
        stmt = stmt.where(FollowUp.done_at.is_not(None)).order_by(FollowUp.done_at.desc())
    else:
        stmt = stmt.order_by(FollowUp.done_at.is_not(None), FollowUp.due_date)
    today = org_today(t.db, t.org_id)
    return [_out(r, today) for r in t.db.execute(stmt.limit(limit)).all()]


@router.get("/summary", response_model=FollowUpSummary)
def summary(t: Viewer) -> FollowUpSummary:
    today = org_today(t.db, t.org_id)
    mine = FollowUp.assigned_to == t.user_id

    def n(cond):
        return func.count(case((cond, 1)))

    row = t.db.execute(
        select(n(FollowUp.due_date < today), n(FollowUp.due_date == today), n(FollowUp.due_date > today),
               n((FollowUp.due_date < today) & mine), n((FollowUp.due_date == today) & mine))
        .where(FollowUp.org_id == t.org_id, FollowUp.done_at.is_(None))
    ).one()
    return FollowUpSummary(today=today, overdue=row[0], due_today=row[1], upcoming=row[2],
                           mine_overdue=row[3], mine_due_today=row[4])


@router.post("", response_model=FollowUpOut, status_code=201)
def create_follow_up(body: FollowUpIn, t: Member) -> FollowUpOut:
    customer_id = body.customer_id
    if body.invoice_id:
        inv_customer = t.db.scalar(select(Invoice.customer_id).where(Invoice.id == body.invoice_id,
                                                                     Invoice.org_id == t.org_id))
        if inv_customer is None:
            raise HTTPException(422, "Unknown invoice")
        if customer_id and customer_id != inv_customer:
            raise HTTPException(422, "Invoice belongs to another customer")
        customer_id = inv_customer
    elif t.db.scalar(select(Customer.id).where(Customer.id == customer_id, Customer.org_id == t.org_id)) is None:
        raise HTTPException(422, "Unknown customer")
    assignee = body.assigned_to or t.user_id
    _check_assignee(t, assignee)
    f = FollowUp(org_id=t.org_id, customer_id=customer_id, invoice_id=body.invoice_id, title=body.title,
                 due_date=body.due_date, assigned_to=assignee, created_by=t.user_id)
    t.db.add(f)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="follow_up", entity_id=f.id,
          after={"title": f.title, "due_date": str(f.due_date), "assigned_to": str(assignee)})
    return _one(t, f.id)


@router.patch("/{follow_up_id}", response_model=FollowUpOut)
def update_follow_up(follow_up_id: uuid.UUID, body: FollowUpPatch, t: Member) -> FollowUpOut:
    f = t.db.scalar(select(FollowUp).where(FollowUp.id == follow_up_id, FollowUp.org_id == t.org_id))
    if f is None:
        raise HTTPException(404, "Follow-up not found")
    sent = body.model_fields_set
    before = {"title": f.title, "due_date": str(f.due_date), "done": f.done_at is not None}
    if "title" in sent and body.title is not None:
        if not body.title.strip():
            raise HTTPException(422, "title is required")
        f.title = body.title.strip()
    if "due_date" in sent and body.due_date is not None:
        f.due_date = body.due_date
    if "assigned_to" in sent:
        if body.assigned_to is not None:
            _check_assignee(t, body.assigned_to)
        f.assigned_to = body.assigned_to
    if body.done is True and f.done_at is None:
        f.done_at = datetime.now(UTC)
        f.done_by = t.user_id
        f.done_note = (body.done_note or "").strip() or None
        remark = f"Follow-up done: {f.title}" + (f" — {f.done_note}" if f.done_note else "")
        t.db.add(Note(org_id=t.org_id, customer_id=f.customer_id, invoice_id=f.invoice_id, user_id=t.user_id,
                      body=remark))
    elif body.done is False and f.done_at is not None:
        f.done_at = f.done_by = f.done_note = None
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="follow_up", entity_id=f.id,
          before=before, after={"title": f.title, "due_date": str(f.due_date), "done": f.done_at is not None})
    return _one(t, f.id)


@router.delete("/{follow_up_id}", status_code=204)
def delete_follow_up(follow_up_id: uuid.UUID, t: Member) -> None:
    f = t.db.scalar(select(FollowUp).where(FollowUp.id == follow_up_id, FollowUp.org_id == t.org_id))
    if f is None:
        raise HTTPException(404, "Follow-up not found")
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="follow_up", entity_id=f.id,
          before={"title": f.title, "due_date": str(f.due_date)})
    t.db.delete(f)
