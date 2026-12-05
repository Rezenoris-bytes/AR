"""Remarks on customers / invoices, with author and time (replaces the CUST REMARKS column)."""
import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.audit import audit
from app.deps import ROLE_RANK, Member, Viewer
from app.models import Customer, Invoice, Note, User
from app.schemas import NoteIn, NoteOut

router = APIRouter(prefix="/notes", tags=["notes"])


@router.get("", response_model=list[NoteOut])
def list_notes(t: Viewer, customer_id: uuid.UUID | None = None, invoice_id: uuid.UUID | None = None,
               limit: int = 100) -> list[NoteOut]:
    if not (customer_id or invoice_id):
        raise HTTPException(422, "customer_id or invoice_id is required")
    stmt = (select(Note, User.email).outerjoin(User, User.id == Note.user_id).where(Note.org_id == t.org_id))
    if customer_id:
        stmt = stmt.where(Note.customer_id == customer_id)
    if invoice_id:
        stmt = stmt.where(Note.invoice_id == invoice_id)
    rows = t.db.execute(stmt.order_by(Note.created_at.desc()).limit(min(limit, 500))).all()
    return [NoteOut.model_validate({**NoteOut.model_validate(n).model_dump(), "author_email": e}) for n, e in rows]


@router.post("", response_model=NoteOut, status_code=201)
def create_note(body: NoteIn, t: Member) -> NoteOut:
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
    n = Note(org_id=t.org_id, customer_id=customer_id, invoice_id=body.invoice_id, user_id=t.user_id,
             body=body.body.strip())
    t.db.add(n)
    t.db.flush()
    t.db.refresh(n)
    email = t.db.scalar(select(User.email).where(User.id == t.user_id))
    return NoteOut.model_validate({**NoteOut.model_validate(n).model_dump(), "author_email": email})


@router.delete("/{note_id}", status_code=204)
def delete_note(note_id: uuid.UUID, t: Member) -> None:
    n = t.db.scalar(select(Note).where(Note.id == note_id, Note.org_id == t.org_id))
    if n is None:
        raise HTTPException(404, "Note not found")
    if n.user_id != t.user_id and ROLE_RANK[t.role] < ROLE_RANK["admin"]:
        raise HTTPException(403, "Only the author or an admin can delete a note")
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="note", entity_id=n.id,
          before={"body": n.body, "customer_id": str(n.customer_id)})
    t.db.delete(n)
