from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.auth import mint_dev_token
from app.config import get_settings
from app.deps import CurrentUser
from app.models import Membership, Organization
from app.schemas import DevTokenIn, MembershipOut, MeOut, OrgOut, TokenOut

router = APIRouter(tags=["auth"])


@router.post("/auth/dev-token", response_model=TokenOut)
def dev_token(body: DevTokenIn) -> TokenOut:
    """Local development login when Supabase isn't configured. Disabled in production."""
    s = get_settings()
    if not s.auth_dev_mode or s.env == "production":
        raise HTTPException(404)
    return TokenOut(access_token=mint_dev_token(body.email))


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
