"""Zoho Books integration (India DC by default).

Flow: admin clicks Connect -> Zoho consent -> /integrations/zoho/callback (org taken from our signed,
encrypted, 10-minute `state`, never from the query string) -> refresh token stored Fernet-encrypted
in org_integrations -> sync job pulls customers + invoices into this org only.
"""
import json
import secrets
import time
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urlencode

import httpx
import redis
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.config import get_settings
from app.crypto import decrypt_json, encrypt_json
from app.models import Customer, Import, Invoice, OrgIntegration, Payment
from app.money import status_for
from app.services.parsing import parse_amount
from app.validation import normalize_phone_in
from app.worker import redis_key

PROVIDER = "zoho_books"
SCOPES = "ZohoBooks.contacts.READ,ZohoBooks.invoices.READ,ZohoBooks.settings.READ"
PER_PAGE = 200
SKIP_STATUSES = {"draft"}


class ZohoError(RuntimeError):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.zoho_client_id and s.zoho_client_secret and s.secrets_encryption_key)


def _fernet() -> Fernet:
    return Fernet(get_settings().secrets_encryption_key.encode())


# ------------------------------------------------------------------ OAuth
def make_state(org_id: uuid.UUID, user_id: uuid.UUID) -> str:
    payload = {"org": str(org_id), "user": str(user_id), "n": secrets.token_urlsafe(8)}
    return _fernet().encrypt(json.dumps(payload).encode()).decode()


def read_state(state: str) -> tuple[uuid.UUID, uuid.UUID]:
    try:
        d = json.loads(_fernet().decrypt(state.encode(), ttl=600))
        return uuid.UUID(d["org"]), uuid.UUID(d["user"])
    except (InvalidToken, KeyError, ValueError) as e:
        raise ZohoError("Connection link expired or invalid. Please try again.") from e


def authorize_url(org_id: uuid.UUID, user_id: uuid.UUID) -> str:
    s = get_settings()
    q = {"scope": SCOPES, "client_id": s.zoho_client_id, "response_type": "code",
         "redirect_uri": s.zoho_redirect_uri, "access_type": "offline", "prompt": "consent",
         "state": make_state(org_id, user_id)}
    return f"{s.zoho_accounts_url}/oauth/v2/auth?{urlencode(q)}"


def _accounts_server(candidate: str | None) -> str:
    """Only accept Zoho's own accounts servers (callback param could be tampered with)."""
    default = get_settings().zoho_accounts_url
    if candidate and candidate.startswith("https://accounts.zoho.") and candidate.count("/") == 2:
        return candidate
    return default


def _json(resp: httpx.Response) -> dict:
    # parse_float=Decimal: Zoho amounts never pass through binary floats.
    try:
        data = json.loads(resp.text, parse_float=Decimal)
    except json.JSONDecodeError as e:
        raise ZohoError(f"Zoho returned {resp.status_code}: {resp.text[:200]}") from e
    if resp.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        msg = data.get("message") or data.get("error") or resp.text[:200]
        raise ZohoError(f"Zoho error ({resp.status_code}): {msg}")
    return data


def exchange_code(code: str, accounts_server: str | None) -> dict:
    s = get_settings()
    server = _accounts_server(accounts_server)
    with httpx.Client(timeout=30) as c:
        data = _json(c.post(f"{server}/oauth/v2/token", data={
            "code": code, "client_id": s.zoho_client_id, "client_secret": s.zoho_client_secret,
            "redirect_uri": s.zoho_redirect_uri, "grant_type": "authorization_code"}))
    if "refresh_token" not in data:
        raise ZohoError("Zoho did not return a refresh token")
    return {"refresh_token": data["refresh_token"], "access_token": data["access_token"],
            "expires_in": int(data.get("expires_in", 3600)), "accounts_server": server,
            "api_domain": data.get("api_domain") or s.zoho_api_url.split("/books")[0]}


def revoke(refresh_token: str, accounts_server: str) -> None:
    try:
        with httpx.Client(timeout=15) as c:
            c.post(f"{_accounts_server(accounts_server)}/oauth/v2/token/revoke", params={"token": refresh_token})
    except httpx.HTTPError:
        pass  # disconnect locally regardless


# ------------------------------------------------------------------ API client
class ZohoClient:
    def __init__(self, org_id: uuid.UUID, integ: OrgIntegration):
        self.org_id = org_id
        self.creds = decrypt_json(integ.encrypted_credentials)
        self.zoho_org = integ.external_account_id
        self.base = f"{self.creds['api_domain'].rstrip('/')}/books/v3"
        self.http = httpx.Client(timeout=60)
        self._r = redis.Redis.from_url(get_settings().redis_url)

    def close(self):
        self.http.close()

    def _token(self, force: bool = False) -> str:
        key = redis_key(self.org_id, "zoho", "access_token")
        if not force:
            cached = self._r.get(key)
            if cached:
                return _fernet().decrypt(cached).decode()
        s = get_settings()
        data = _json(self.http.post(f"{self.creds['accounts_server']}/oauth/v2/token", data={
            "refresh_token": self.creds["refresh_token"], "client_id": s.zoho_client_id,
            "client_secret": s.zoho_client_secret, "grant_type": "refresh_token"}))
        token = data["access_token"]
        ttl = max(int(data.get("expires_in", 3600)) - 120, 60)
        self._r.setex(key, ttl, _fernet().encrypt(token.encode()))
        return token

    def get(self, path: str, **params) -> dict:
        if self.zoho_org and "organization_id" not in params:
            params["organization_id"] = self.zoho_org
        force_refresh = False
        for attempt in range(5):
            headers = {"Authorization": f"Zoho-oauthtoken {self._token(force=force_refresh)}"}
            r = self.http.get(f"{self.base}{path}", params=params, headers=headers)
            force_refresh = False
            if r.status_code == 401 and attempt == 0:
                force_refresh = True  # token revoked/expired early: refresh once and retry
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(2 ** attempt, 20))  # Zoho rate limit / transient error
                continue
            return _json(r)
        raise ConnectionError(f"Zoho unavailable for {path}")

    def pages(self, path: str, key: str, **params):
        page = 1
        while True:
            data = self.get(path, page=page, per_page=PER_PAGE, **params)
            yield from data.get(key, [])
            if not data.get("page_context", {}).get("has_more_page"):
                return
            page += 1

def list_organizations(creds: dict) -> list[dict]:
    with httpx.Client(timeout=30) as c:
        r = c.get(f"{creds['api_domain'].rstrip('/')}/books/v3/organizations",
                  headers={"Authorization": f"Zoho-oauthtoken {creds['access_token']}"})
    return [{"organization_id": str(o["organization_id"]), "name": o.get("name"),
             "currency_code": o.get("currency_code")} for o in _json(r).get("organizations", [])]


# ------------------------------------------------------------------ connect / store
def save_connection(db: Session, org_id: uuid.UUID, user_id: uuid.UUID, tok: dict) -> OrgIntegration:
    orgs = list_organizations(tok)
    if not orgs:
        raise ZohoError("No Zoho Books organisation found on this Zoho account")
    integ = db.scalar(select(OrgIntegration).where(OrgIntegration.org_id == org_id,
                                                   OrgIntegration.provider == PROVIDER))
    if integ is None:
        integ = OrgIntegration(org_id=org_id, provider=PROVIDER)
        db.add(integ)
    integ.encrypted_credentials = encrypt_json({k: tok[k] for k in ("refresh_token", "accounts_server",
                                                                    "api_domain")})
    integ.config = {"organizations": orgs, "connected_by": str(user_id),
                    "connected_at": datetime.now(UTC).isoformat()}
    if len(orgs) == 1:
        integ.external_account_id, integ.status = orgs[0]["organization_id"], "active"
        integ.config = {**integ.config, "zoho_org_name": orgs[0]["name"]}
    else:
        integ.external_account_id, integ.status = None, "needs_org_selection"
    db.flush()
    audit(db, org_id=org_id, user_id=user_id, action="connect", entity="integration",
          entity_id=integ.id, after={"provider": PROVIDER, "status": integ.status})
    return integ


def select_organization(db: Session, integ: OrgIntegration, zoho_org_id: str) -> None:
    match = [o for o in (integ.config or {}).get("organizations", []) if o["organization_id"] == zoho_org_id]
    if not match:
        raise ZohoError("That Zoho organisation is not on the connected account")
    integ.external_account_id, integ.status = zoho_org_id, "active"
    integ.config = {**integ.config, "zoho_org_name": match[0]["name"]}


# ------------------------------------------------------------------ sync
def _d(v) -> date | None:
    return date.fromisoformat(v) if v else None


def _phone(c: dict) -> str | None:
    for k in ("mobile", "phone"):
        try:
            p = normalize_phone_in(c.get(k))
            if p:
                return p
        except ValueError:
            continue
    return None


def _link(zi: dict) -> str | None:
    url = zi.get("invoice_url")
    return url if isinstance(url, str) and url.startswith("https://") else None


def run_sync(db: Session, org_id: uuid.UUID, import_id: uuid.UUID) -> None:
    imp = db.get(Import, import_id)
    integ = db.scalar(select(OrgIntegration).where(OrgIntegration.org_id == org_id,
                                                   OrgIntegration.provider == PROVIDER))
    if imp is None or integ is None or integ.status != "active":
        raise ZohoError("Zoho Books is not connected for this organisation")
    imp.status = "running"
    db.commit()
    client = ZohoClient(org_id, integ)
    stats = {"customers_created": 0, "customers_updated": 0, "invoices_created": 0,
             "invoices_updated": 0, "skipped": 0, "payments": 0}
    errors: list[dict] = []
    try:
        by_ext = {c.external_id: c for c in db.scalars(
            select(Customer).where(Customer.org_id == org_id, Customer.source == "zoho"))}
        by_name = {c.name.strip().lower(): c for c in db.scalars(select(Customer).where(Customer.org_id == org_id))}
        for zc in client.pages("/contacts", "contacts", contact_type="customer"):
            ext = str(zc["contact_id"])
            name = (zc.get("contact_name") or zc.get("company_name") or "").strip()
            if not name:
                continue
            c = by_ext.get(ext) or by_name.get(name.lower())
            if c is None:
                c = Customer(org_id=org_id, name=name[:300], source="zoho", external_id=ext)
                db.add(c)
                stats["customers_created"] += 1
            else:
                stats["customers_updated"] += 1
            c.source, c.external_id, c.name = "zoho", ext, name[:300]
            c.phone_e164 = _phone(zc) or c.phone_e164
            c.email = zc.get("email") or c.email
            gst = (zc.get("gst_no") or "").strip().upper()
            if len(gst) == 15:
                c.gstin = gst
            by_ext[ext] = c
            by_name[name.lower()] = c
        db.flush()
        imp.processed_rows = len(by_ext)
        db.commit()

        inv_by_ext = {i.external_id: i for i in db.scalars(
            select(Invoice).where(Invoice.org_id == org_id, Invoice.source == "zoho"))}
        inv_by_num = {i.number: i for i in db.scalars(select(Invoice).where(Invoice.org_id == org_id))}
        n = 0
        for zi in client.pages("/invoices", "invoices"):
            n += 1
            status = (zi.get("status") or "").lower()
            if status in SKIP_STATUSES:
                stats["skipped"] += 1
                continue
            num = str(zi.get("invoice_number") or "").strip()
            try:
                if (zi.get("currency_code") or "INR") != "INR":
                    raise ValueError(f"currency {zi.get('currency_code')} not supported yet")
                cust = by_ext.get(str(zi.get("customer_id")))
                if cust is None:
                    raise ValueError(f"customer {zi.get('customer_name')!r} not found in Zoho contacts")
                total = parse_amount(zi.get("total"))
                balance = parse_amount(zi.get("balance", zi.get("total")))
                paid = max(total - balance, 0)
                issue, due = _d(zi.get("date")), _d(zi.get("due_date")) or _d(zi.get("date"))
                inv = inv_by_ext.get(str(zi["invoice_id"])) or inv_by_num.get(num)
                if inv is None:
                    if status == "void":
                        stats["skipped"] += 1
                        continue
                    inv = Invoice(org_id=org_id, number=num[:100], customer_id=cust.id, issue_date=issue,
                                  due_date=due, amount_paise=total, amount_paid_paise=paid, source="zoho",
                                  external_id=str(zi["invoice_id"]), status=status_for(total, paid),
                                  payment_link_url=_link(zi))
                    db.add(inv)
                    stats["invoices_created"] += 1
                else:
                    before = {"amount_paise": inv.amount_paise, "amount_paid_paise": inv.amount_paid_paise,
                              "status": inv.status}
                    inv.source, inv.external_id = "zoho", str(zi["invoice_id"])
                    inv.customer_id, inv.issue_date, inv.due_date = cust.id, issue, due
                    inv.amount_paise = total
                    old_paid = inv.amount_paid_paise
                    inv.amount_paid_paise = min(max(inv.amount_paid_paise, paid), total)
                    inv.payment_link_url = _link(zi) or inv.payment_link_url
                    if inv.amount_paid_paise > old_paid:  # balance went down in Zoho since the last sync
                        db.add(Payment(org_id=org_id, invoice_id=inv.id, customer_id=cust.id,
                                       amount_paise=inv.amount_paid_paise - old_paid, paid_at=datetime.now(UTC),
                                       source="zoho", external_ref=f"sync:{imp.id}:{zi['invoice_id']}"[:100]))
                        stats["payments"] += 1
                    inv.status = "written_off" if status == "void" else status_for(
                        total, inv.amount_paid_paise, inv.status)
                    after = {"amount_paise": inv.amount_paise, "amount_paid_paise": inv.amount_paid_paise,
                             "status": inv.status}
                    if before != after:
                        audit(db, org_id=org_id, user_id=imp.created_by, action="zoho_sync", entity="invoice",
                              entity_id=inv.id, before=before, after=after)
                    stats["invoices_updated"] += 1
                inv_by_ext[inv.external_id], inv_by_num[inv.number] = inv, inv
            except (ValueError, KeyError) as e:
                errors.append({"row": n, "invoice": num, "error": str(e)})
            if n % 200 == 0:
                imp.processed_rows = n
                db.commit()
        imp.total_rows = imp.processed_rows = n
        imp.error_rows = len(errors)
        imp.created_rows = stats["customers_created"] + stats["invoices_created"]
        imp.updated_rows = stats["customers_updated"] + stats["invoices_updated"]
        imp.meta = {"zoho": stats, "first_errors": errors[:50]}
        imp.status, imp.finished_at = "done", datetime.now(UTC)
        integ.config = {**integ.config, "last_sync_at": datetime.now(UTC).isoformat(), "last_sync": stats}
        audit(db, org_id=org_id, user_id=imp.created_by, action="zoho_sync", entity="import",
              entity_id=imp.id, after={**stats, "errors": len(errors)})
        db.commit()
    except Exception as e:
        db.rollback()
        imp = db.get(Import, import_id)
        imp.status, imp.error_message, imp.finished_at = "failed", str(e)[:1000], datetime.now(UTC)
        db.commit()
        if isinstance(e, ConnectionError):
            raise
    finally:
        client.close()
