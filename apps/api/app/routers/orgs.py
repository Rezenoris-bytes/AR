import uuid

from fastapi import APIRouter
from sqlalchemy import select

from app.audit import audit
from app.db import set_tenant_context
from app.deps import CurrentUser, Viewer
from app.models import Membership, Organization, OrgSettings, ReminderRule, User
from app.schemas import MemberOut, OrgCreate, OrgOut

router = APIRouter(tags=["organisations"])

DEFAULT_RULES = [(-3, "payment_reminder_upcoming"), (0, "payment_reminder_due"),
                 (3, "payment_reminder_overdue"), (7, "payment_reminder_overdue"),
                 (15, "payment_reminder_overdue_firm"), (30, "payment_reminder_overdue_final")]


@router.post("/orgs", response_model=OrgOut, status_code=201)
def create_org(body: OrgCreate, user: CurrentUser) -> Organization:
    db = user.db
    org_id = uuid.uuid4()
    set_tenant_context(db, org_id=org_id)  # new org becomes the context for these inserts
    org = Organization(id=org_id, name=body.name.strip())
    db.add(org)
    db.flush()
    db.add(Membership(org_id=org_id, user_id=user.user_id, role="owner"))
    db.add(OrgSettings(org_id=org_id))
    for offset, tpl in DEFAULT_RULES:
        for lang in ("en", "hi"):
            db.add(ReminderRule(org_id=org_id, offset_days=offset, template_name=tpl, language=lang))
    audit(db, org_id=org_id, user_id=user.user_id, action="create", entity="organization",
          entity_id=org_id, after={"name": org.name})
    db.flush()
    db.refresh(org)
    return org


@router.get("/org", response_model=OrgOut)
def current_org(t: Viewer) -> Organization:
    return t.db.get(Organization, t.org_id)


@router.get("/org/members", response_model=list[MemberOut])
def members(t: Viewer) -> list[MemberOut]:
    rows = t.db.execute(
        select(User.id, User.email, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.org_id == t.org_id)
    ).all()
    return [MemberOut(user_id=i, email=e, role=r) for i, e, r in rows]
