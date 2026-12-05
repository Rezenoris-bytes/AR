"""Meta WhatsApp Cloud API: per-org credentials, template + text sends, webhook signatures."""
import hashlib
import hmac
import time
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.crypto import decrypt_json, encrypt_json
from app.models import OrgIntegration

PROVIDER = "whatsapp"


class WhatsAppError(Exception):
    def __init__(self, message: str, retryable: bool = False, code: int | None = None):
        super().__init__(message)
        self.retryable, self.code = retryable, code


def integration(db: Session, org_id: uuid.UUID) -> OrgIntegration | None:
    return db.scalar(select(OrgIntegration).where(OrgIntegration.org_id == org_id,
                                                  OrgIntegration.provider == PROVIDER))


def save_credentials(db: Session, org_id: uuid.UUID, phone_number_id: str, access_token: str | None,
                     waba_id: str | None, display_phone: str | None) -> OrgIntegration:
    i = integration(db, org_id)
    if i is None:
        i = OrgIntegration(org_id=org_id, provider=PROVIDER)
        db.add(i)
    i.external_account_id = phone_number_id
    if access_token:
        i.encrypted_credentials = encrypt_json({"access_token": access_token})
    i.config = {**(i.config or {}), "waba_id": waba_id, "display_phone": display_phone}
    i.status = "active"
    return i


def to_wa(phone_e164: str) -> str:
    return phone_e164.lstrip("+")


def verify_signature(raw: bytes, header: str | None) -> bool:
    secret = get_settings().whatsapp_app_secret
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


class WhatsAppClient:
    def __init__(self, integ: OrgIntegration, http: httpx.Client | None = None):
        if not integ.encrypted_credentials or not integ.external_account_id:
            raise WhatsAppError("WhatsApp is not connected for this organisation")
        self.token = decrypt_json(integ.encrypted_credentials)["access_token"]
        self.phone_number_id = integ.external_account_id
        self.http = http or httpx.Client(timeout=20)

    def _post(self, payload: dict) -> str:
        url = f"{get_settings().graph_api_url}/{self.phone_number_id}/messages"
        for attempt in range(3):
            try:
                r = self.http.post(url, json=payload, headers={"Authorization": f"Bearer {self.token}"})
            except httpx.HTTPError as e:
                if attempt == 2:
                    raise WhatsAppError(f"network error: {e}", retryable=True) from e
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == 2:
                    raise WhatsAppError(f"WhatsApp API {r.status_code}", retryable=True, code=r.status_code)
                time.sleep(2 ** attempt)
                continue
            data = r.json() if r.content else {}
            if r.status_code >= 400:
                err = data.get("error", {})
                code = err.get("code")
                # 131047: outside 24h window; 132xxx: template problems; 131026: undeliverable
                raise WhatsAppError(f"{err.get('message', r.text)[:300]} (code {code})", code=code)
            return data["messages"][0]["id"]
        raise WhatsAppError("unreachable")

    def send_template(self, to: str, name: str, language: str, params: list[str]) -> str:
        comp = [{"type": "body", "parameters": [{"type": "text", "text": p or "-"} for p in params]}] if params else []
        return self._post({"messaging_product": "whatsapp", "to": to, "type": "template",
                           "template": {"name": name, "language": {"code": language}, "components": comp}})

    def send_text(self, to: str, body: str) -> str:
        return self._post({"messaging_product": "whatsapp", "to": to, "type": "text",
                           "text": {"preview_url": True, "body": body}})

    def phone_info(self) -> dict:
        r = self.http.get(f"{get_settings().graph_api_url}/{self.phone_number_id}",
                          params={"fields": "display_phone_number,verified_name"},
                          headers={"Authorization": f"Bearer {self.token}"})
        if r.status_code >= 400:
            raise WhatsAppError(f"could not verify phone number id: {r.text[:300]}", code=r.status_code)
        return r.json()

    def close(self):
        self.http.close()
