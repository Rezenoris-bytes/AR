"""Team: invite people by link, change roles, remove members, password reset links.

No email service is needed: an owner/admin creates a link and shares it (WhatsApp, email, chat).
Links carry a random token; only its SHA-256 is stored. Invites last 7 days, reset links 24 hours.
"""
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select, text

from app.audit import audit
from app.auth import link_token_hash, new_link_token
from app.config import get_settings
from app.db import set_tenant_context
from app.deps import DB, ROLE_RANK, Admin, CurrentUser
from app.models import Membership, Organization, OrgInvite, User
from app.schemas import (
    InviteAcceptIn,
    InviteCreatedOut,
    InviteIn,
    InviteOut,
    InvitePreviewOut,
    LinkOut,
    MemberOut,
    MemberRoleIn,
    OrgOut,
)

router = APIRouter(tags=["team"])

INVITE_DAYS = 7
RESET_HOURS = 24


def _link(path: str, token: str) -> str:
    return f"{get_settings().web_url.rstrip('/')}{path}?token={token}"


def _invite_out(i: OrgInvite, now: datetime) -> InviteOut:
    out = InviteOut.model_validate(i)
    out.expired = i.expires_at <= now
    return out


# ---- invites (owner/admin)

@router.get("/org/invites", response_model=list[InviteOut])
def list_invites(t: Admin) -> list[InviteOut]:
    now = datetime.now(UTC)
    rows = t.db.scalars(
        select(OrgInvite).where(OrgInvite.accepted_at.is_(None), OrgInvite.revoked_at.is_(None))
        .order_by(OrgInvite.created_at.desc())
    ).all()
    return [_invite_out(i, now) for i in rows]


@router.post("/org/invites", response_model=InviteCreatedOut, status_code=201)
def create_invite(body: InviteIn, t: Admin) -> InviteCreatedOut:
    email = str(body.email).lower()
    already = t.db.scalar(
        select(func.count()).select_from(Membership).join(User, User.id == Membership.user_id)
        .where(Membership.org_id == t.org_id, func.lower(User.email) == email)
    )
    if already:
        raise HTTPException(status.HTTP_409_CONFLICT, "This person is already in your team")
    # one open invite per email: replace older ones
    now = datetime.now(UTC)
    for old in t.db.scalars(select(OrgInvite).where(
            OrgInvite.email == email, OrgInvite.accepted_at.is_(None), OrgInvite.revoked_at.is_(None))):
        old.revoked_at = now
    token, digest = new_link_token()
    inv = OrgInvite(org_id=t.org_id, email=email, role=body.role, token_hash=digest, invited_by=t.user_id,
                    expires_at=now + timedelta(days=INVITE_DAYS))
    t.db.add(inv)
    t.db.flush()
    t.db.refresh(inv)
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="invite", entity_id=inv.id,
          after={"email": email, "role": body.role})
    return InviteCreatedOut(invite=_invite_out(inv, now), link=_link("/invite", token))


@router.delete("/org/invites/{invite_id}", status_code=204)
def revoke_invite(invite_id: uuid.UUID, t: Admin) -> None:
    inv = t.db.get(OrgInvite, invite_id)
    if inv is None or inv.accepted_at or inv.revoked_at:
        raise HTTPException(404)
    inv.revoked_at = datetime.now(UTC)
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="revoke", entity="invite", entity_id=inv.id,
          before={"email": inv.email})


# ---- accepting (the invited person)

def _lookup(db, token: str):
    return db.execute(text("SELECT * FROM invite_lookup(:h)"), {"h": link_token_hash(token)}).first()


def _status(row) -> str:
    if row.revoked_at:
        return "revoked"
    if row.accepted_at:
        return "used"
    if row.expires_at <= datetime.now(UTC):
        return "expired"
    return "valid"


@router.get("/invites/preview", response_model=InvitePreviewOut)
def preview_invite(db: DB, token: str = Query(min_length=10, max_length=200)) -> InvitePreviewOut:
    """No login needed: the invite page shows who invited you before you sign up."""
    row = _lookup(db, token)
    if row is None:
        raise HTTPException(404, "This invite link is not valid")
    return InvitePreviewOut(org_name=row.org_name, email=row.email, role=row.role, status=_status(row))


@router.post("/invites/accept", response_model=OrgOut)
def accept_invite(body: InviteAcceptIn, user: CurrentUser) -> Organization:
    db = user.db
    row = _lookup(db, body.token)
    if row is None:
        raise HTTPException(404, "This invite link is not valid")
    st = _status(row)
    if st != "valid":
        raise HTTPException(status.HTTP_410_GONE, {
            "expired": "This invite has expired. Ask for a new link.",
            "used": "This invite has already been used.",
            "revoked": "This invite was cancelled. Ask for a new link."}[st])
    if row.email.lower() != (user.email or "").lower():
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"This invite is for {row.email}. Sign in with that email to accept it.")
    set_tenant_context(db, org_id=row.org_id)  # invite verified: act inside the inviting org
    exists = db.scalar(select(Membership).where(Membership.org_id == row.org_id, Membership.user_id == user.user_id))
    if exists is None:
        db.add(Membership(org_id=row.org_id, user_id=user.user_id, role=row.role))
    inv = db.get(OrgInvite, row.id)
    inv.accepted_at = datetime.now(UTC)
    inv.accepted_by = user.user_id
    audit(db, org_id=row.org_id, user_id=user.user_id, action="accept", entity="invite", entity_id=row.id,
          after={"email": row.email, "role": row.role})
    db.flush()
    return db.get(Organization, row.org_id)


# ---- members (owner/admin)

def _member(t: Admin, user_id: uuid.UUID) -> Membership:
    m = t.db.scalar(select(Membership).where(Membership.org_id == t.org_id, Membership.user_id == user_id))
    if m is None:
        raise HTTPException(404, "Not a member of this organisation")
    return m


def _owners(t: Admin) -> int:
    return t.db.scalar(select(func.count()).select_from(Membership)
                       .where(Membership.org_id == t.org_id, Membership.role == "owner"))


def _may_manage(t: Admin, target_role: str) -> None:
    if target_role == "owner" and t.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can change an owner")


@router.patch("/org/members/{user_id}", response_model=MemberOut)
def change_role(user_id: uuid.UUID, body: MemberRoleIn, t: Admin) -> MemberOut:
    m = _member(t, user_id)
    _may_manage(t, m.role)
    _may_manage(t, body.role)
    if ROLE_RANK[body.role] > ROLE_RANK[t.role]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't give a role higher than your own")
    if m.role == "owner" and body.role != "owner" and _owners(t) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "The organisation needs at least one owner")
    before = m.role
    m.role = body.role
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="membership", entity_id=m.id,
          before={"role": before}, after={"role": body.role})
    email = t.db.scalar(select(User.email).where(User.id == user_id))
    return MemberOut(user_id=user_id, email=email, role=m.role)


@router.delete("/org/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, t: Admin) -> None:
    m = _member(t, user_id)
    _may_manage(t, m.role)
    if m.role == "owner" and _owners(t) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "The organisation needs at least one owner")
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="membership", entity_id=m.id,
          before={"user_id": str(user_id), "role": m.role})
    t.db.delete(m)


@router.post("/org/members/{user_id}/reset-link", response_model=LinkOut)
def reset_link(user_id: uuid.UUID, t: Admin) -> LinkOut:
    """A one-time link that lets this team member set a new password. Share it with them privately."""
    _member(t, user_id)
    token, digest = new_link_token()
    expires = datetime.now(UTC) + timedelta(hours=RESET_HOURS)
    ok = t.db.scalar(text("SELECT create_password_reset(:u, :h, :x)"), {"u": user_id, "h": digest, "x": expires})
    if not ok:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can reset an owner's password")
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="reset_link", entity="user", entity_id=user_id)
    return LinkOut(link=_link("/reset-password", token), expires_at=expires)
