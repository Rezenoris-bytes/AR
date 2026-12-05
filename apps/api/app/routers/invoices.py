import uuid
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.audit import audit, snapshot
from app.deps import Admin, Member, Viewer
from app.models import Customer, Invoice, Membership, SavedView
from app.money import outstanding, status_for
from app.schemas import InvoiceCreate, InvoiceOut, InvoiceUpdate, Page, ViewFilters
from app.services.clock import org_today
from app.services.custom import definitions, filter_clauses, merge_custom, parse_filters

router = APIRouter(prefix="/invoices", tags=["invoices"])
FIELDS = ("number", "due_date", "amount_paise", "amount_paid_paise", "status", "paused_until",
          "payment_link_url", "assigned_to", "custom")
OPEN = ("pending", "partially_paid", "disputed")


def _out(i: Invoice, customer_name: str | None = None, today: date | None = None,
         customer_custom: dict | None = None) -> InvoiceOut:
    skip = ("outstanding_paise", "customer_name", "days_overdue", "customer_custom")
    owed = outstanding(i.amount_paise, i.amount_paid_paise)
    overdue = max(((today or date.today()) - i.due_date).days, 0) if owed and i.status in OPEN else 0
    return InvoiceOut.model_validate(
        {**{c: getattr(i, c) for c in InvoiceOut.model_fields if c not in skip},
         "outstanding_paise": owed, "customer_name": customer_name, "days_overdue": overdue,
         "customer_custom": customer_custom or {}}
    )


def _get(t, invoice_id: uuid.UUID) -> Invoice:
    i = t.db.scalar(select(Invoice).where(Invoice.id == invoice_id, Invoice.org_id == t.org_id))
    if i is None:
        raise HTTPException(404, "Invoice not found")
    return i


def _check_assignee(t, user_id: uuid.UUID | None) -> None:
    if user_id and t.db.scalar(select(Membership.id).where(Membership.org_id == t.org_id,
                                                           Membership.user_id == user_id)) is None:
        raise HTTPException(422, "Assignee is not a member of this organisation")


def _check_link(url: str | None) -> None:
    if url and not url.startswith(("https://", "http://")):
        raise HTTPException(422, "Payment link must start with https://")


def apply_filters(stmt, f: ViewFilters, today: date, inv_defs: dict | None = None, cust_defs: dict | None = None):
    """``stmt`` must already join Customer."""
    if f.status:
        stmt = stmt.where(Invoice.status == f.status)
    if f.open_only or f.overdue_only or f.min_days_overdue is not None or f.max_days_overdue is not None:
        stmt = stmt.where(Invoice.status.in_(OPEN), Invoice.amount_paid_paise < Invoice.amount_paise)
    if f.overdue_only:
        stmt = stmt.where(Invoice.due_date < today)
    if f.min_days_overdue is not None:
        stmt = stmt.where(Invoice.due_date <= today - timedelta(days=f.min_days_overdue))
    if f.max_days_overdue is not None:
        stmt = stmt.where(Invoice.due_date >= today - timedelta(days=f.max_days_overdue))
    if f.assigned_to:
        stmt = stmt.where(Invoice.assigned_to == f.assigned_to)
    if f.q:
        stmt = stmt.where(Invoice.number.ilike(f"%{f.q}%") | Customer.name.ilike(f"%{f.q}%"))
    for c in filter_clauses(Invoice.custom, f.custom, inv_defs):
        stmt = stmt.where(c)
    for c in filter_clauses(Customer.custom, f.customer_custom, cust_defs):
        stmt = stmt.where(c)
    return stmt


@router.get("", response_model=Page[InvoiceOut])
def list_invoices(
    t: Viewer, status: str | None = None, customer_id: uuid.UUID | None = None, q: str | None = None,
    open_only: bool = False, overdue_only: bool = False, assigned_to: uuid.UUID | None = None,
    min_days_overdue: int | None = Query(None, ge=0), max_days_overdue: int | None = Query(None, ge=0),
    cf: list[str] | None = Query(None, description="invoice custom field filter key:value, repeatable"),
    ccf: list[str] | None = Query(None, description="customer custom field filter key:value (e.g. region:South)"),
    view_id: uuid.UUID | None = None, sort: str = Query("due_date", pattern=r"^-?(due_date|amount|number|customer)$"),
    limit: int = Query(50, le=500), offset: int = 0,
) -> Page[InvoiceOut]:
    today = org_today(t.db, t.org_id)
    base = ViewFilters()
    if view_id:
        v = t.db.scalar(select(SavedView).where(SavedView.id == view_id, SavedView.org_id == t.org_id))
        if v is None:
            raise HTTPException(404, "View not found")
        base = ViewFilters.model_validate(v.filters or {})
    # explicit query params narrow the view further
    f = base.model_copy(update={k: val for k, val in {
        "status": status, "q": q, "assigned_to": assigned_to, "min_days_overdue": min_days_overdue,
        "max_days_overdue": max_days_overdue}.items() if val is not None})
    f.open_only = f.open_only or open_only
    f.overdue_only = f.overdue_only or overdue_only
    f.custom = {**f.custom, **parse_filters(cf)}
    f.customer_custom = {**f.customer_custom, **parse_filters(ccf)}

    stmt = (select(Invoice, Customer.name, Customer.custom).join(Customer, Customer.id == Invoice.customer_id)
            .where(Invoice.org_id == t.org_id))
    if customer_id:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    stmt = apply_filters(stmt, f, today, definitions(t.db, t.org_id, "invoice"),
                         definitions(t.db, t.org_id, "customer"))
    total = t.db.scalar(select(func.count()).select_from(stmt.subquery()))
    col = {"due_date": Invoice.due_date, "amount": Invoice.amount_paise - Invoice.amount_paid_paise,
           "number": Invoice.number, "customer": Customer.name}[sort.lstrip("-")]
    order = col.desc() if sort.startswith("-") else col
    rows = t.db.execute(stmt.order_by(order, Invoice.number).limit(limit).offset(offset)).all()
    return Page(items=[_out(i, n, today, cc) for i, n, cc in rows], total=total)


@router.post("", response_model=InvoiceOut, status_code=201)
def create_invoice(body: InvoiceCreate, t: Member) -> InvoiceOut:
    # customer must be visible in THIS org (RLS + explicit check) -> no cross-org linking.
    if t.db.scalar(select(Customer.id).where(Customer.id == body.customer_id,
                                             Customer.org_id == t.org_id)) is None:
        raise HTTPException(422, "Unknown customer")
    _check_assignee(t, body.assigned_to)
    _check_link(body.payment_link_url)
    data = body.model_dump()
    try:
        data["custom"] = merge_custom(definitions(t.db, t.org_id, "invoice"), {}, data["custom"])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    i = Invoice(org_id=t.org_id, source="manual", **data)
    t.db.add(i)
    try:
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "Invoice number already exists") from e
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="invoice",
          entity_id=i.id, after=snapshot(i, FIELDS))
    t.db.refresh(i)
    return _out(i, today=org_today(t.db, t.org_id))


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: uuid.UUID, t: Viewer) -> InvoiceOut:
    i = _get(t, invoice_id)
    return _out(i, t.db.scalar(select(Customer.name).where(Customer.id == i.customer_id)),
                org_today(t.db, t.org_id))


@router.patch("/{invoice_id}", response_model=InvoiceOut)
def update_invoice(invoice_id: uuid.UUID, body: InvoiceUpdate, t: Member) -> InvoiceOut:
    i = _get(t, invoice_id)
    before = snapshot(i, FIELDS)
    data = body.model_dump(exclude_unset=True)
    if "status" in data:
        new = data.pop("status")
        i.status = new if new != "pending" else status_for(i.amount_paise, i.amount_paid_paise)
    if "assigned_to" in data:
        _check_assignee(t, data["assigned_to"])
    if "payment_link_url" in data:
        _check_link(data["payment_link_url"])
    if "custom" in data:
        try:
            data["custom"] = merge_custom(definitions(t.db, t.org_id, "invoice"), i.custom, data["custom"] or {})
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
    for k, v in data.items():
        setattr(i, k, v)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="invoice",
          entity_id=i.id, before=before, after=snapshot(i, FIELDS))
    t.db.refresh(i)
    return _out(i, t.db.scalar(select(Customer.name).where(Customer.id == i.customer_id)),
                org_today(t.db, t.org_id))


@router.delete("/{invoice_id}", status_code=204)
def delete_invoice(invoice_id: uuid.UUID, t: Admin) -> None:
    i = _get(t, invoice_id)
    before = snapshot(i, FIELDS)
    t.db.delete(i)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="invoice",
          entity_id=invoice_id, before=before)
