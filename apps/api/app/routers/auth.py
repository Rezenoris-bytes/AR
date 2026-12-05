import hashlib
import logging
import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import logs
from app.auth import DUMMY_HASH, check_password, hash_password, link_token_hash, mint_dev_token, mint_token
from app.config import get_settings
from app.db import set_tenant_context
from app.deps import DB, CurrentUser
from app.models import Membership, Organization, User
from app.schemas import (
    ChangePasswordIn,
    DevTokenIn,
    MembershipOut,
    MeOut,
    OrgOut,
    PasswordLoginIn,
    ResetPasswordIn,
    SignupIn,
    TokenOut,
)

router = APIRouter(tags=["auth"])
log = logging.getLogger(__name__)

MAX_FAILED_LOGINS = 10  # per email, per window
FAILED_LOGIN_WINDOW_S = 15 * 60


def _redis():
    import redis

    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)


def _fail_key(email: str) -> str:
    return "login-fail:" + hashlib.sha256(email.encode()).hexdigest()[:32]


def _too_many_failures(email: str) -> bool:
    try:
        r = _redis()
        try:
            return int(r.get(_fail_key(email)) or 0) >= MAX_FAILED_LOGINS
        finally:
            r.close()
    except Exception as e:  # Redis down: don't lock everyone out
        logs.log(log, logging.WARNING, "login rate limit unavailable", error=type(e).__name__)
        return False


def _record_failure(email: str, *, reset: bool = False) -> None:
    try:
        r = _redis()
        try:
            if reset:
                r.delete(_fail_key(email))
            else:
                pipe = r.pipeline()
                pipe.incr(_fail_key(email))
                pipe.expire(_fail_key(email), FAILED_LOGIN_WINDOW_S)
                pipe.execute()
        finally:
            r.close()
    except Exception:  # noqa: S110 - best effort
        pass


def _token(user_id: uuid.UUID, email: str) -> TokenOut:
    return TokenOut(access_token=mint_token(user_id, email, get_settings().auth_token_hours))


@router.post("/auth/signup", response_model=TokenOut, status_code=201)
def signup(body: SignupIn, db: DB) -> TokenOut:
    """Create an account with email + password. Turn off with ALLOW_SIGNUP=false."""
    if not get_settings().allow_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign-ups are closed. Ask your administrator for access.")
    email = str(body.email).lower()
    uid = uuid.uuid4()
    set_tenant_context(db, user_id=uid)
    try:
        with db.begin_nested():
            db.add(User(id=uid, email=email))
            db.flush()
            db.execute(
                text("INSERT INTO user_credentials (user_id, email_lower, password_hash) VALUES (:u, :e, :h)"),
                {"u": uid, "e": email, "h": hash_password(body.password)},
            )
    except IntegrityError as e:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An account with this email already exists. Sign in instead."
        ) from e
    return _token(uid, email)


@router.post("/auth/login", response_model=TokenOut)
def login(body: PasswordLoginIn, db: DB) -> TokenOut:
    email = str(body.email).lower()
    if _too_many_failures(email):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again in 15 minutes.")
    row = db.execute(text("SELECT user_id, password_hash FROM auth_lookup(:e)"), {"e": email}).first()
    if row is None:
        check_password(body.password, DUMMY_HASH)  # same work either way
        ok = False
    else:
        ok = check_password(body.password, row.password_hash)
    if not ok:
        _record_failure(email)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    _record_failure(email, reset=True)
    return _token(row.user_id, email)


@router.post("/auth/dev-token", response_model=TokenOut)
def dev_token(body: DevTokenIn) -> TokenOut:
    """Local development login when Supabase isn't configured. Disabled in production."""
    s = get_settings()
    if not s.auth_dev_mode or s.env == "production":
        raise HTTPException(404)
    return TokenOut(access_token=mint_dev_token(body.email))


@router.post("/auth/reset-password", response_model=TokenOut)
def reset_password(body: ResetPasswordIn, db: DB) -> TokenOut:
    """Use a reset link (from an owner/admin, or the server command) to set a new password. Logs you in."""
    uid = db.scalar(text("SELECT use_password_reset(:h, :p)"),
                    {"h": link_token_hash(body.token), "p": hash_password(body.password)})
    if uid is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This reset link is invalid, used or expired. Ask for a new one."
        )
    set_tenant_context(db, user_id=uid)
    email = db.scalar(select(User.email).where(User.id == uid))
    _record_failure(email, reset=True)
    return _token(uid, email)


@router.post("/auth/change-password", status_code=204)
def change_password(body: ChangePasswordIn, user: CurrentUser) -> None:
    email = (user.email or "").lower()
    if _too_many_failures(email):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again in 15 minutes.")
    row = user.db.execute(text("SELECT user_id, password_hash FROM auth_lookup(:e)"), {"e": email}).first()
    if row is None or row.user_id != user.user_id or not check_password(body.current_password, row.password_hash):
        _record_failure(email)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is wrong")
    user.db.scalar(text("SELECT set_own_password(:p)"), {"p": hash_password(body.new_password)})


@router.get("/me", response_model=MeOut)
def me(user: CurrentUser) -> MeOut:
    rows = user.db.execute(
        select(Organization, Membership.role)
        .join(Membership, Membership.org_id == Organization.id)
        .where(Membership.user_id == user.user_id)
        .order_by(Organization.created_at)
    ).all()
    return MeOut(
        id=user.user_id,
        email=user.email,
        memberships=[MembershipOut(org=OrgOut.model_validate(o), role=r) for o, r in rows],
    )
