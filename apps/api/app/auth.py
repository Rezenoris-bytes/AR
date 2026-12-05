"""Login tokens and passwords.

Built-in login: /auth/signup and /auth/login check an email + password and issue an HS256 JWT
signed with AUTH_JWT_SECRET. Supabase tokens are still accepted if SUPABASE_URL is set (optional).
"""
import base64
import hashlib
import hmac
import os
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


def _hs_key() -> str | None:
    s = get_settings()
    return s.auth_jwt_secret or s.supabase_jwt_secret


def verify_token(token: str) -> Claims:
    s = get_settings()
    try:
        if key := _hs_key():
            payload = jwt.decode(token, key, algorithms=["HS256"], audience=s.jwt_audience)
        elif s.supabase_url:
            key = _jwks_client(s.supabase_url).get_signing_key_from_jwt(token).key
            payload = jwt.decode(token, key, algorithms=["ES256", "RS256"], audience=s.jwt_audience)
        else:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Auth not configured")
        return Claims(user_id=uuid.UUID(payload["sub"]), email=payload.get("email") or "")
    except (jwt.PyJWTError, KeyError, ValueError) as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token") from e


def mint_token(user_id: uuid.UUID, email: str, ttl_hours: int) -> str:
    key = _hs_key()
    if not key:
        raise RuntimeError("AUTH_JWT_SECRET is required to issue login tokens")
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "email": email.lower(), "aud": get_settings().jwt_audience,
         "iat": now, "exp": now + timedelta(hours=ttl_hours), "role": "authenticated"},
        key,
        algorithm="HS256",
    )


def mint_dev_token(email: str, ttl_hours: int = 24) -> str:
    """Dev/test only. Deterministic user id per email so logins are stable."""
    sub = uuid.uuid5(uuid.NAMESPACE_URL, f"dev-user:{email.lower()}")
    return mint_token(sub, email, ttl_hours)


def new_link_token() -> tuple[str, str]:
    """(token for the link, SHA-256 hex stored in the database)."""
    t = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
    return t, link_token_hash(t)


def link_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# Passwords: scrypt from the standard library. Stored as scrypt$n$r$p$salt$hash (base64).
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(dk)}"


def check_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        want = base64.b64decode(dk)
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(want))
        return hmac.compare_digest(got, want)
    except (ValueError, TypeError):
        return False


# Spent on unknown emails too, so response time doesn't reveal which emails have accounts.
DUMMY_HASH = hash_password(os.urandom(12).hex())
