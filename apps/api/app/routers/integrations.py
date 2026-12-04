from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit import audit
from app.config import get_settings
from app.db import new_session, set_tenant_context
from app.deps import Admin, Member, Viewer
from app.models import Import, Membership, OrgIntegration
from app.schemas import ImportOut
from app.services import zoho

router = APIRouter(prefix="/integrations", tags=["integrations"])


class IntegrationOut(BaseModel):
    provider: str
    status: str
    configured: bool  # app-level OAuth client present
    external_account_id: str | None = None
    account_name: str | None = None
    organizations: list[dict] = []
    last_sync_at: str | None = None
    last_sync: dict | None = None


class AuthorizeOut(BaseModel):
    url: str


class SelectOrgIn(BaseModel):
    organization_id: str


def _zoho(t) -> OrgIntegration | None:
    return t.db.scalar(select(OrgIntegration).where(OrgIntegration.org_id == t.org_id,
                                                    OrgIntegration.provider == zoho.PROVIDER))


@router.get("/zoho", response_model=IntegrationOut)
def zoho_status(t: Viewer) -> IntegrationOut:
    i = _zoho(t)
    if i is None:
        return IntegrationOut(provider=zoho.PROVIDER, status="disconnected", configured=zoho.configured())
    cfg = i.config or {}
    return IntegrationOut(  # credentials are never returned
        provider=i.provider, status=i.status, configured=zoho.configured(),
        external_account_id=i.external_account_id, account_name=cfg.get("zoho_org_name"),
        organizations=cfg.get("organizations", []) if i.status == "needs_org_selection" else [],
        last_sync_at=cfg.get("last_sync_at"), last_sync=cfg.get("last_sync"))


@router.post("/zoho/authorize", response_model=AuthorizeOut)
def zoho_authorize(t: Admin) -> AuthorizeOut:
    if not zoho.configured():
        raise HTTPException(503, "Zoho is not configured on the server (ZOHO_CLIENT_ID / ZOHO_CLIENT_SECRET)")
    return AuthorizeOut(url=zoho.authorize_url(t.org_id, t.user_id))


@router.get("/zoho/callback", include_in_schema=False)
def zoho_callback(state: str, code: str | None = None, error: str | None = None,
                  accounts_server: str | None = None, location: str | None = None) -> RedirectResponse:
    """Browser redirect from Zoho. No bearer token here: the org comes from our encrypted state."""
    web = get_settings().web_url

    def back(qs: str) -> RedirectResponse:
        return RedirectResponse(f"{web}/imports?tab=zoho&{qs}", status_code=302)

    if error or not code:
        return back(f"zoho=error&reason={error or 'cancelled'}")
    try:
        org_id, user_id = zoho.read_state(state)
    except zoho.ZohoError:
        return back("zoho=error&reason=expired")
    db = new_session()
    try:
        set_tenant_context(db, org_id=org_id, user_id=user_id)
        role = db.scalar(select(Membership.role).where(Membership.org_id == org_id, Membership.user_id == user_id))
        if role not in ("owner", "admin"):
            return back("zoho=error&reason=forbidden")
        tok = zoho.exchange_code(code, accounts_server)
        integ = zoho.save_connection(db, org_id, user_id, tok)
        db.commit()
        return back(f"zoho={'connected' if integ.status == 'active' else 'select_org'}")
    except IntegrityError:
        db.rollback()
        return back("zoho=error&reason=already_linked")  # this Zoho org is linked to another account
    except zoho.ZohoError as e:
        db.rollback()
        from urllib.parse import quote
        return back(f"zoho=error&reason={quote(str(e)[:150])}")
    finally:
        db.close()


@router.post("/zoho/organization", response_model=IntegrationOut)
def zoho_select_org(body: SelectOrgIn, t: Admin) -> IntegrationOut:
    i = _zoho(t)
    if i is None:
        raise HTTPException(404, "Zoho is not connected")
    try:
        zoho.select_organization(t.db, i, body.organization_id)
        t.db.flush()
    except zoho.ZohoError as e:
        raise HTTPException(422, str(e)) from e
    except IntegrityError as e:
        raise HTTPException(409, "This Zoho organisation is already linked to another account") from e
    return zoho_status(t)


@router.post("/zoho/sync", response_model=ImportOut, status_code=202)
def zoho_sync(t: Member) -> Import:
    from app.worker import sync_zoho

    i = _zoho(t)
    if i is None or i.status != "active":
        raise HTTPException(409, "Connect Zoho Books first")
    running = t.db.scalar(select(Import).where(Import.org_id == t.org_id, Import.source == "zoho",
                                               Import.status.in_(("queued", "running"))))
    if running:
        return running
    imp = Import(org_id=t.org_id, created_by=t.user_id, kind="invoices", source="zoho",
                 filename="Zoho Books", status="queued")
    t.db.add(imp)
    t.db.commit()
    sync_zoho.delay(org_id=str(t.org_id), import_id=str(imp.id))
    t.db.refresh(imp)
    return imp


@router.delete("/zoho", status_code=204)
def zoho_disconnect(t: Admin) -> None:
    from app.crypto import decrypt_json

    i = _zoho(t)
    if i is None:
        return
    try:
        creds = decrypt_json(i.encrypted_credentials)
        zoho.revoke(creds["refresh_token"], creds["accounts_server"])
    except Exception:  # noqa: S110 - disconnect locally even if revoke fails
        pass
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="disconnect", entity="integration",
          entity_id=i.id, before={"provider": i.provider, "status": i.status})
    t.db.delete(i)
