"""Request dependencies: authenticated user -> membership -> tenant context.

The org is NEVER taken from a request body or path. The client may send
``X-Org-Id`` to choose between orgs it belongs to (org switcher); it is only
honoured if a membership row for (user, org) exists. Otherwise 403.
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import logs
from app.auth import verify_token
from app.db import new_session, set_tenant_context
from app.models import ROLES, Membership, User

bearer = HTTPBearer(auto_error=False)
ROLE_RANK = {r: i for i, r in enumerate(reversed(ROLES))}  # viewer=0 ... owner=3


@dataclass
class UserContext:
    db: Session
    user_id: uuid.UUID
    email: str


@dataclass
class Tenant:
    db: Session
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: str


def _db_session() -> Iterator[Session]:
    s = new_session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


# scope="function": commit happens BEFORE the response is sent.
DB = Annotated[Session, Depends(_db_session, scope="function")]


def current_user(db: DB, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> UserContext:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    claims = verify_token(creds.credentials)
    set_tenant_context(db, user_id=claims.user_id)
    db.execute(
        insert(User)
        .values(id=claims.user_id, email=claims.email or f"{claims.user_id}@unknown")
        .on_conflict_do_nothing(index_elements=[User.id])
    )
    return UserContext(db=db, user_id=claims.user_id, email=claims.email)


CurrentUser = Annotated[UserContext, Depends(current_user)]


def tenant(user: CurrentUser, x_org_id: Annotated[str | None, Header()] = None) -> Tenant:
    rows = user.db.execute(select(Membership.org_id, Membership.role).where(Membership.user_id == user.user_id)).all()
    if not rows:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No organisation membership")
    if x_org_id:
        try:
            wanted = uuid.UUID(x_org_id)
        except ValueError as e:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not a member of this organisation") from e
        match = [r for r in rows if r.org_id == wanted]
        if not match:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not a member of this organisation")
        org_id, role = match[0]
    elif len(rows) == 1:
        org_id, role = rows[0]
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Select an organisation (X-Org-Id)")
    set_tenant_context(user.db, org_id=org_id)
    logs.set_org(org_id, user.user_id)
    return Tenant(db=user.db, user_id=user.user_id, org_id=org_id, role=role)


CurrentTenant = Annotated[Tenant, Depends(tenant)]


def require_role(min_role: str):
    def checker(t: CurrentTenant) -> Tenant:
        if ROLE_RANK[t.role] < ROLE_RANK[min_role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires {min_role} role")
        return t

    return checker


Viewer = CurrentTenant
Member = Annotated[Tenant, Depends(require_role("member"))]
Admin = Annotated[Tenant, Depends(require_role("admin"))]
Owner = Annotated[Tenant, Depends(require_role("owner"))]
