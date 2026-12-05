"""Run / preview reminders and manage the WhatsApp connection."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.audit import audit
from app.config import get_settings
from app.deps import Admin, Viewer
from app.services import whatsapp
from app.services.clock import now_utc
from app.services.reminders import run_for_org, settings_for, window_check

router = APIRouter(tags=["reminders"])


class ReminderItem(BaseModel):
    invoice_id: str
    invoice_number: str
    customer: str
    offset_days: int
    scheduled_for: str
    status: str
    reason: str | None
    content: str | None
    language: str | None


class ReminderRunOut(BaseModel):
    mode: str
    ran: bool
    reason: str | None = None
    window_open: bool
    window_reason: str | None = None
    planned: int = 0
    queued: int = 0
    dry_run: int = 0
    skipped: int = 0
    duplicates: int = 0
    items: list[ReminderItem] = []


def _out(res, window_reason) -> ReminderRunOut:
    return ReminderRunOut(mode=res.mode, ran=res.ran, reason=res.reason, window_open=window_reason is None,
                          window_reason=window_reason, planned=res.planned, queued=len(res.queued),
                          dry_run=res.dry_run, skipped=res.skipped, duplicates=res.duplicates, items=res.items)


@router.get("/reminders/preview", response_model=ReminderRunOut)
def preview(t: Viewer) -> ReminderRunOut:
    """What the next run would send today (nothing is recorded or sent)."""
    s = settings_for(t.db, t.org_id)
    res = run_for_org(t.db, t.org_id, preview=True)
    return _out(res, window_check(s, now_utc()))


@router.post("/reminders/run", response_model=ReminderRunOut)
def run_now(t: Admin, ignore_window: bool = False) -> ReminderRunOut:
    """Run the engine now for this org (live mode queues real sends; dry-run only records)."""
    from app.worker import send_message

    s = settings_for(t.db, t.org_id)
    res = run_for_org(t.db, t.org_id, force_window=ignore_window)
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="reminders_run", entity="org", entity_id=t.org_id,
          after={"queued": len(res.queued), "dry_run": res.dry_run, "skipped": res.skipped, "mode": res.mode})
    t.db.commit()
    for iid in res.queued:
        send_message.delay(org_id=str(t.org_id), interaction_id=str(iid))
    return _out(res, window_check(s, now_utc()))


# ---------------------------------------------------------------- WhatsApp connection
class WhatsAppIn(BaseModel):
    phone_number_id: str = Field(pattern=r"^\d{5,30}$")
    access_token: str | None = Field(default=None, min_length=20, max_length=1000)
    waba_id: str | None = Field(default=None, pattern=r"^\d{5,30}$")
    verify: bool = True


class WhatsAppOut(BaseModel):
    status: str
    phone_number_id: str | None = None
    waba_id: str | None = None
    display_phone: str | None = None
    verified_name: str | None = None
    webhook_configured: bool  # app secret + verify token present on the server


def _wa_out(i) -> WhatsAppOut:
    s = get_settings()
    hook = bool(s.whatsapp_app_secret and s.whatsapp_verify_token)
    if i is None:
        return WhatsAppOut(status="disconnected", webhook_configured=hook)
    c = i.config or {}
    return WhatsAppOut(status=i.status, phone_number_id=i.external_account_id, waba_id=c.get("waba_id"),
                       display_phone=c.get("display_phone"), verified_name=c.get("verified_name"),
                       webhook_configured=hook)


@router.get("/integrations/whatsapp", response_model=WhatsAppOut)
def whatsapp_status(t: Viewer) -> WhatsAppOut:
    return _wa_out(whatsapp.integration(t.db, t.org_id))


@router.put("/integrations/whatsapp", response_model=WhatsAppOut)
def whatsapp_connect(body: WhatsAppIn, t: Admin) -> WhatsAppOut:
    from sqlalchemy.exc import IntegrityError

    existing = whatsapp.integration(t.db, t.org_id)
    if not body.access_token and not (existing and existing.encrypted_credentials):
        raise HTTPException(422, "access_token is required")
    i = whatsapp.save_credentials(t.db, t.org_id, body.phone_number_id, body.access_token, body.waba_id, None)
    try:
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "This WhatsApp number is already connected to another organisation") from e
    if body.verify:
        client = whatsapp.WhatsAppClient(i)
        try:
            info = client.phone_info()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(422, f"Meta rejected these credentials: {e}") from e
        finally:
            client.close()
        i.config = {**i.config, "display_phone": info.get("display_phone_number"),
                    "verified_name": info.get("verified_name")}
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="connect", entity="integration",
          entity_id="whatsapp", after={"phone_number_id": body.phone_number_id})  # never the token
    t.db.flush()
    return _wa_out(i)


@router.delete("/integrations/whatsapp", status_code=204)
def whatsapp_disconnect(t: Admin) -> None:
    i = whatsapp.integration(t.db, t.org_id)
    if i is not None:
        audit(t.db, org_id=t.org_id, user_id=t.user_id, action="disconnect", entity="integration",
              entity_id="whatsapp")
        t.db.delete(i)
