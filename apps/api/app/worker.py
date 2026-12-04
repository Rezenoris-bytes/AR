"""Celery app. Every tenant task MUST receive org_id and runs inside tenant_session."""
import functools
import uuid

from celery import Celery

from app.config import get_settings
from app.db import tenant_session

celery_app = Celery("collect", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery_app.conf.update(
    timezone="Asia/Kolkata",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    beat_schedule={},  # reminder schedule added in Phase 5
)


class MissingOrgId(ValueError):
    pass


def tenant_task(**celery_kwargs):
    """Decorator: task(org_id=..., ...) -> fn(db, org_id, ...), with RLS context set."""

    def wrap(fn):
        @functools.wraps(fn)
        def run(*args, org_id: str | uuid.UUID | None = None, **kwargs):
            if not org_id:
                raise MissingOrgId(f"{fn.__name__} requires org_id")
            oid = uuid.UUID(str(org_id))
            with tenant_session(oid) as db:
                return fn(db, oid, *args, **kwargs)

        return celery_app.task(name=f"collect.{fn.__name__}", **celery_kwargs)(run)

    return wrap


def redis_key(org_id: uuid.UUID | str, *parts: str) -> str:
    """All Redis keys are namespaced per org."""
    return ":".join(("org", str(org_id), *parts))


def storage_path(org_id: uuid.UUID | str, *parts: str) -> str:
    return "/".join(("orgs", str(org_id), *parts))


@tenant_task()
def count_customers(db, org_id):
    """Smoke-test task used by the isolation tests."""
    from sqlalchemy import func, select

    from app.models import Customer

    return db.scalar(select(func.count()).select_from(Customer))
