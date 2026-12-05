import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


def audit(
    db: Session, *, org_id: uuid.UUID, user_id: uuid.UUID | None, action: str, entity: str,
    entity_id: Any = None, before: dict | None = None, after: dict | None = None,
) -> None:
    db.add(AuditLog(
        org_id=org_id, user_id=user_id, action=action, entity=entity,
        entity_id=str(entity_id) if entity_id is not None else None,
        before=_jsonable(before), after=_jsonable(after),
    ))


def _jsonable(d: dict | None) -> dict | None:
    if d is None:
        return None
    return {k: _val(v) for k, v in d.items()}


def _val(v):
    if isinstance(v, (int, float, str, bool, type(None))):
        return v
    if isinstance(v, (list, tuple)):
        return [_val(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _val(x) for k, x in v.items()}
    return str(v)


def snapshot(obj, fields: tuple[str, ...]) -> dict:
    return {f: getattr(obj, f) for f in fields}
