import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.audit import audit, snapshot
from app.deps import Admin, Member, Viewer
from app.models import Customer
from app.schemas import CustomerCreate, CustomerOut, CustomerUpdate, Page
from app.services.custom import definitions, filter_clauses, merge_custom, parse_filters

router = APIRouter(prefix="/customers", tags=["customers"])
FIELDS = ("name", "phone_e164", "email", "whatsapp_opt_in", "opt_in_source", "call_opt_in", "custom")


def _get(t, customer_id: uuid.UUID) -> Customer:
    # RLS already hides other orgs; the explicit org filter is defence in depth.
    c = t.db.scalar(select(Customer).where(Customer.id == customer_id, Customer.org_id == t.org_id))
    if c is None:
        raise HTTPException(404, "Customer not found")
    return c


def _custom(t, current: dict | None, changes: dict) -> dict:
    try:
        return merge_custom(definitions(t.db, t.org_id, "customer"), current, changes)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("", response_model=Page[CustomerOut])
def list_customers(
    t: Viewer, q: str | None = None, cf: list[str] | None = Query(None), limit: int = Query(50, le=500),
    offset: int = 0,
) -> Page[CustomerOut]:
    stmt = select(Customer).where(Customer.org_id == t.org_id)
    if q:
        stmt = stmt.where(Customer.name.ilike(f"%{q}%") | Customer.phone_e164.ilike(f"%{q}%"))
    for c in filter_clauses(Customer.custom, parse_filters(cf), definitions(t.db, t.org_id, "customer")):
        stmt = stmt.where(c)
    total = t.db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = t.db.scalars(stmt.order_by(Customer.name).limit(limit).offset(offset)).all()
    return Page(items=items, total=total)


@router.post("", response_model=CustomerOut, status_code=201)
def create_customer(body: CustomerCreate, t: Member) -> Customer:
    data = body.model_dump()
    data["custom"] = _custom(t, {}, data["custom"])
    c = Customer(org_id=t.org_id, source="manual", **data)
    if c.whatsapp_opt_in:
        c.opt_in_at = datetime.now(UTC)
        c.opt_in_source = c.opt_in_source or "manual"
    t.db.add(c)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="customer",
          entity_id=c.id, after=snapshot(c, FIELDS))
    t.db.refresh(c)
    return c


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: uuid.UUID, t: Viewer) -> Customer:
    return _get(t, customer_id)


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(customer_id: uuid.UUID, body: CustomerUpdate, t: Member) -> Customer:
    c = _get(t, customer_id)
    before = snapshot(c, FIELDS)
    data = body.model_dump(exclude_unset=True)
    if "custom" in data:
        data["custom"] = _custom(t, c.custom, data["custom"] or {})
    if data.get("whatsapp_opt_in") and not c.whatsapp_opt_in:
        c.opt_in_at = datetime.now(UTC)
        data.setdefault("opt_in_source", "manual")
    for k, v in data.items():
        setattr(c, k, v)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="customer",
          entity_id=c.id, before=before, after=snapshot(c, FIELDS))
    t.db.refresh(c)
    return c


@router.delete("/{customer_id}", status_code=204)
def delete_customer(customer_id: uuid.UUID, t: Admin) -> None:
    c = _get(t, customer_id)
    before = snapshot(c, FIELDS)
    try:
        t.db.delete(c)
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "Customer has invoices") from e
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="customer",
          entity_id=customer_id, before=before)
