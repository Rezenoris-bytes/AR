"""Celery app. Every tenant task MUST receive org_id and runs inside tenant_session."""

import functools
import uuid

from celery import Celery

from app import logs
from app.config import get_settings
from app.db import tenant_session

if not get_settings().celery_eager:
    logs.setup()
    logs.init_sentry(get_settings(), "worker")

celery_app = Celery("collect", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery_app.conf.update(
    timezone="Asia/Kolkata",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    beat_schedule={
        "reminders-tick": {"task": "collect.reminders_tick", "schedule": 15 * 60},
        "promises-tick": {"task": "collect.promises_tick", "schedule": 60 * 60},
    },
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
            logs.set_org(oid)
            try:
                with tenant_session(oid) as db:
                    return fn(db, oid, *args, **kwargs)
            finally:
                logs.set_org(None)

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


# ---------------------------------------------------------------- reminders (Phase 5)
def _org_ids() -> list[str]:
    """All org ids via the SECURITY DEFINER list_org_ids() (no tenant context needed, ids only)."""
    from sqlalchemy import text

    from app.db import new_session

    with new_session() as s:
        return [str(r) for r in s.execute(text("SELECT list_org_ids()")).scalars()]


@celery_app.task(name="collect.reminders_tick")
def reminders_tick():
    for oid in _org_ids():
        run_reminders.delay(org_id=oid)


@tenant_task()
def run_reminders(db, org_id, force_window: bool = False):
    from app.services.reminders import run_for_org

    res = run_for_org(db, org_id, force_window=force_window)
    db.commit()  # send tasks must see the queued rows
    for iid in res.queued:
        send_message.delay(org_id=str(org_id), interaction_id=str(iid))
    return {
        "ran": res.ran,
        "reason": res.reason,
        "queued": len(res.queued),
        "dry_run": res.dry_run,
        "skipped": res.skipped,
    }


def _send(task, org_id: str | None = None, interaction_id: str = ""):
    from app.services.sending import RateLimited, send_queued
    from app.services.whatsapp import WhatsAppError

    if not org_id:
        raise MissingOrgId("send_message requires org_id")
    oid = uuid.UUID(str(org_id))
    try:
        with tenant_session(oid) as db:
            return send_queued(db, oid, uuid.UUID(interaction_id))
    except RateLimited as e:
        if get_settings().celery_eager:
            raise
        raise task.retry(countdown=60) from e
    except WhatsAppError as e:
        if get_settings().celery_eager or task.request.retries >= task.max_retries:
            with tenant_session(oid) as db:
                from app.models import Interaction

                it = db.get(Interaction, uuid.UUID(interaction_id))
                if it and it.status == "queued":
                    it.status, it.meta = "failed", {**it.meta, "error": str(e)}
            return "failed"
        raise task.retry(countdown=2**task.request.retries * 30) from e


send_message = celery_app.task(name="collect.send_message", bind=True, max_retries=5)(_send)


@celery_app.task(name="collect.promises_tick")
def promises_tick():
    for oid in _org_ids():
        check_promises.delay(org_id=oid)


@tenant_task()
def check_promises(db, org_id):
    from app.services.promises import mark_missed

    return mark_missed(db, org_id)


# ---------------------------------------------------------------- AI replies (Phase 6)
@tenant_task(autoretry_for=(ConnectionError,), retry_backoff=True, max_retries=3)
def classify_reply(db, org_id, interaction_id: str):
    from app.services.replies import handle_reply

    result = handle_reply(db, org_id, uuid.UUID(interaction_id))
    db.commit()
    for iid in result.get("send", []):
        send_message.delay(org_id=str(org_id), interaction_id=str(iid))
    return result
