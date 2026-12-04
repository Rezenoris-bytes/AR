import uuid

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.audit import audit, snapshot
from app.deps import Admin, Member, Viewer
from app.models import Customer, Invoice
from app.money import outstanding, status_for
from app.schemas import InvoiceCreate, InvoiceOut, InvoiceUpdate, Page

router = APIRouter(prefix="/invoices", tags=["invoices"])
FIELDS = ("number", "due_date", "amount_paise", "amount_paid_paise", "status", "paused_until")


def _out(i: Invoice, customer_name: str | None = None) -> InvoiceOut:
    skip = ("outstanding_paise", "customer_name")
    return InvoiceOut.model_validate(
        {**{c: getattr(i, c) for c in InvoiceOut.model_fields if c not in skip},
         "outstanding_paise": outstanding(i.amount_paise, i.amount_paid_paise),
         "customer_name": customer_name}
    )


def _get(t, invoice_id: uuid.UUID) -> Invoice:
    i = t.db.scalar(select(Invoice).where(Invoice.id == invoice_id, Invoice.org_id == t.org_id))
    if i is None:
        raise HTTPException(404, "Invoice not found")
    return i


@router.get("", response_model=Page[InvoiceOut])
def list_invoices(
    t: Viewer, status: str | None = None, customer_id: uuid.UUID | None = None, q: str | None = None,
    open_only: bool = False, limit: int = Query(50, le=500), offset: int = 0,
) -> Page[InvoiceOut]:
    stmt = (select(Invoice, Customer.name).join(Customer, Customer.id == Invoice.customer_id)
            .where(Invoice.org_id == t.org_id))
    if status:
        stmt = stmt.where(Invoice.status == status)
    if open_only:
        stmt = stmt.where(Invoice.status.in_(("pending", "partially_paid", "disputed")))
    if customer_id:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    if q:
        stmt = stmt.where(Invoice.number.ilike(f"%{q}%") | Customer.name.ilike(f"%{q}%"))
    total = t.db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = t.db.execute(stmt.order_by(Invoice.due_date, Invoice.number).limit(limit).offset(offset)).all()
    return Page(items=[_out(i, n) for i, n in rows], total=total)


@router.post("", response_model=InvoiceOut, status_code=201)
def create_invoice(body: InvoiceCreate, t: Member) -> InvoiceOut:
    # customer must be visible in THIS org (RLS + explicit check) -> no cross-org linking.
    if t.db.scalar(select(Customer.id).where(Customer.id == body.customer_id,
                                             Customer.org_id == t.org_id)) is None:
        raise HTTPException(422, "Unknown customer")
    i = Invoice(org_id=t.org_id, source="manual", **body.model_dump())
    t.db.add(i)
    try:
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "Invoice number already exists") from e
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="invoice",
          entity_id=i.id, after=snapshot(i, FIELDS))
    t.db.refresh(i)
    return _out(i)


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: uuid.UUID, t: Viewer) -> InvoiceOut:
    i = _get(t, invoice_id)
    return _out(i, t.db.scalar(select(Customer.name).where(Customer.id == i.customer_id)))


@router.patch("/{invoice_id}", response_model=InvoiceOut)
def update_invoice(invoice_id: uuid.UUID, body: InvoiceUpdate, t: Member) -> InvoiceOut:
    i = _get(t, invoice_id)
    before = snapshot(i, FIELDS)
    data = body.model_dump(exclude_unset=True)
    if "status" in data:
        new = data.pop("status")
        i.status = new if new != "pending" else status_for(i.amount_paise, i.amount_paid_paise)
    for k, v in data.items():
        setattr(i, k, v)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="invoice",
          entity_id=i.id, before=before, after=snapshot(i, FIELDS))
    t.db.refresh(i)
    return _out(i)


@router.delete("/{invoice_id}", status_code=204)
def delete_invoice(invoice_id: uuid.UUID, t: Admin) -> None:
    i = _get(t, invoice_id)
    before = snapshot(i, FIELDS)
    t.db.delete(i)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="invoice",
          entity_id=invoice_id, before=before)
