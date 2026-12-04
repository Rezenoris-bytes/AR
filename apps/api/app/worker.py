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
    task_always_eager=get_settings().celery_eager,
    task_eager_propagates=True,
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


@tenant_task()
def process_import(db, org_id, import_id: str):
    from app.models import Import
    from app.services.imports import run_import

    imp = db.get(Import, uuid.UUID(import_id))
    if imp is None:  # RLS: an import id from another org is simply invisible
        raise LookupError("import not found in this organisation")
    run_import(db, imp)


@tenant_task(autoretry_for=(ConnectionError,), retry_backoff=True, max_retries=3)
def sync_zoho(db, org_id, import_id: str):
    from app.services.zoho import run_sync

    run_sync(db, org_id, uuid.UUID(import_id))
