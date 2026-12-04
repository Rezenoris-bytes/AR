import uuid

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.deps import Admin, Viewer
from app.models import AuditLog, Interaction
from app.schemas import AuditOut, InteractionOut, Page

router = APIRouter(tags=["activity"])


@router.get("/interactions", response_model=Page[InteractionOut])
def list_interactions(
    t: Viewer, customer_id: uuid.UUID | None = None, invoice_id: uuid.UUID | None = None,
    limit: int = Query(50, le=500), offset: int = 0,
) -> Page[InteractionOut]:
    stmt = select(Interaction).where(Interaction.org_id == t.org_id)
    if customer_id:
        stmt = stmt.where(Interaction.customer_id == customer_id)
    if invoice_id:
        stmt = stmt.where(Interaction.invoice_id == invoice_id)
    total = t.db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = t.db.scalars(stmt.order_by(Interaction.created_at.desc()).limit(limit).offset(offset)).all()
    return Page(items=items, total=total)


@router.get("/interactions/{interaction_id}", response_model=InteractionOut)
def get_interaction(interaction_id: uuid.UUID, t: Viewer) -> Interaction:
    i = t.db.scalar(select(Interaction).where(Interaction.id == interaction_id,
                                              Interaction.org_id == t.org_id))
    if i is None:
        raise HTTPException(404, "Interaction not found")
    return i


@router.get("/audit-logs", response_model=Page[AuditOut])
def audit_logs(t: Admin, limit: int = Query(50, le=500), offset: int = 0) -> Page[AuditOut]:
    stmt = select(AuditLog).where(AuditLog.org_id == t.org_id)
    total = t.db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = t.db.scalars(stmt.order_by(AuditLog.id.desc()).limit(limit).offset(offset)).all()
    return Page(items=items, total=total)
