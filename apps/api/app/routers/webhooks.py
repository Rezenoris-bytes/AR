"""Inbound webhooks. No bearer token: authenticity comes from signatures, the org from trusted mappings."""
import hmac

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.config import get_settings
from app.services import whatsapp
from app.services.inbound import handle_payload

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get("/whatsapp", response_class=PlainTextResponse)
def whatsapp_verify(mode: str = Query(alias="hub.mode"), token: str = Query(alias="hub.verify_token"),
                    challenge: str = Query(alias="hub.challenge")) -> str:
    expected = get_settings().whatsapp_verify_token
    if mode != "subscribe" or not expected or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(403, "verification failed")
    return challenge


@router.post("/whatsapp")
async def whatsapp_events(request: Request) -> dict:
    raw = await request.body()
    if not whatsapp.verify_signature(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "bad signature")
    import json

    try:
        payload = json.loads(raw)
    except ValueError as e:
        raise HTTPException(400, "invalid JSON") from e
    from app.worker import classify_reply

    for org_id, iid in handle_payload(payload):
        classify_reply.delay(org_id=str(org_id), interaction_id=str(iid))
    return {"ok": True}
