"""Database engine + tenant-aware sessions.

Tenant context lives in ``session.info`` and is re-applied with
``set_config(..., is_local => true)`` at the start of EVERY transaction, so a
commit in the middle of a request (or a Celery task) never drops the context.
"""
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


_SET_CTX = text(
    "SELECT set_config('app.current_org_id', :org, true),"
    "       set_config('app.current_user_id', :usr, true)"
)


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, transaction, connection) -> None:
    org = session.info.get("org_id")
    usr = session.info.get("user_id")
    connection.execute(_SET_CTX, {"org": str(org) if org else "", "usr": str(usr) if usr else ""})


def set_tenant_context(
    session: Session, *, org_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None
) -> None:
    """Set context for this session; applies immediately and to later transactions."""
    if org_id is not None:
        session.info["org_id"] = org_id
    if user_id is not None:
        session.info["user_id"] = user_id
    if session.in_transaction():
        o, u = session.info.get("org_id"), session.info.get("user_id")
        session.execute(_SET_CTX, {"org": str(o) if o else "", "usr": str(u) if u else ""})


def new_session() -> Session:
    return _session_factory()()


@contextmanager
def tenant_session(org_id: uuid.UUID) -> Iterator[Session]:
    """For background jobs/webhooks: a session scoped to exactly one org."""
    if not isinstance(org_id, uuid.UUID):
        org_id = uuid.UUID(str(org_id))
    s = new_session()
    s.info["org_id"] = org_id
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
