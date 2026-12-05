"""Delivering queued WhatsApp messages: per-org rate limit, re-checks, status updates."""
import time
import uuid

import redis
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Customer, Interaction
from app.services import whatsapp
from app.services.clock import now_utc, org_today
from app.services.reminders import settings_for, still_sendable


class RateLimited(Exception):
    pass


def _redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url)


def take_rate_slot(org_id: uuid.UUID, per_minute: int) -> bool:
    from app.worker import redis_key

    key = redis_key(org_id, "wa", "rate", str(int(time.time() // 60)))
    r = _redis()
    n = r.incr(key)
    if n == 1:
        r.expire(key, 120)
    return n <= per_minute


def send_queued(db: Session, org_id: uuid.UUID, interaction_id: uuid.UUID, client=None) -> str:
    """Returns the final status. Raises RateLimited / WhatsAppError(retryable) for Celery to retry."""
    it = db.get(Interaction, interaction_id)
    if it is None or it.status != "queued":
        return it.status if it else "missing"
    s = settings_for(db, org_id)
    if s.reminders_mode != "live":
        it.status, it.meta = "skipped", {**it.meta, "reason": "reminders are no longer live"}
        return it.status
    if it.dedupe_key:  # scheduled reminder: re-check the invoice at send time
        why = still_sendable(db, it, org_today(db, org_id))
        if why:
            it.status, it.meta = "skipped", {**it.meta, "reason": why}
            return it.status
    if not take_rate_slot(org_id, s.max_messages_per_minute):
        raise RateLimited()
    integ = whatsapp.integration(db, org_id)
    if integ is None or integ.status != "active":
        it.status, it.meta = "failed", {**it.meta, "error": "WhatsApp is not connected"}
        return it.status
    cust = db.get(Customer, it.customer_id)
    own = client is None
    client = client or whatsapp.WhatsAppClient(integ)
    try:
        to = whatsapp.to_wa(cust.phone_e164)
        if it.meta.get("free_form"):
            wamid = client.send_text(to, it.content or "")
        else:
            wamid = client.send_template(to, it.meta["wa_template"], it.meta["wa_language"], it.meta.get("params", []))
        it.status, it.external_id = "sent", wamid
        it.meta = {**it.meta, "sent_at": now_utc().isoformat()}
    except whatsapp.WhatsAppError as e:
        if e.retryable:
            raise
        it.status, it.meta = "failed", {**it.meta, "error": str(e), "error_code": e.code}
    finally:
        if own:
            client.close()
    return it.status
