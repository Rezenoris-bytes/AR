"""JWT verification. Next.js logs in with Supabase; FastAPI only verifies."""
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from fastapi import HTTPException, status

from app.config import get_settings


@dataclass(frozen=True)
class Claims:
    user_id: uuid.UUID
    email: str


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{url.rstrip('/')}/auth/v1/.well-known/jwks.json", cache_keys=True)


def verify_token(token: str) -> Claims:
    s = get_settings()
    try:
        if s.supabase_jwt_secret:
            payload = jwt.decode(
                token, s.supabase_jwt_secret, algorithms=["HS256"], audience=s.jwt_audience
            )
        elif s.supabase_url:
            key = _jwks_client(s.supabase_url).get_signing_key_from_jwt(token).key
            payload = jwt.decode(token, key, algorithms=["ES256", "RS256"], audience=s.jwt_audience)
        else:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Auth not configured")
        return Claims(user_id=uuid.UUID(payload["sub"]), email=payload.get("email") or "")
    except (jwt.PyJWTError, KeyError, ValueError) as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token") from e


def mint_dev_token(email: str, ttl_hours: int = 24) -> str:
    """Dev/test only. Deterministic user id per email so logins are stable."""
    s = get_settings()
    if not s.supabase_jwt_secret:
        raise RuntimeError("SUPABASE_JWT_SECRET required for dev tokens")
    sub = uuid.uuid5(uuid.NAMESPACE_URL, f"dev-user:{email.lower()}")
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(sub), "email": email.lower(), "aud": s.jwt_audience,
         "iat": now, "exp": now + timedelta(hours=ttl_hours), "role": "authenticated"},
        s.supabase_jwt_secret,
        algorithm="HS256",
    )
