"""'Today' is the org's local date (Asia/Kolkata by default), never the server's."""
import uuid
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import OrgSettings


def now_utc() -> datetime:
    return datetime.now(UTC)


def org_tz(db: Session, org_id: uuid.UUID) -> ZoneInfo:
    tz = db.scalar(select(OrgSettings.timezone).where(OrgSettings.org_id == org_id))
    return ZoneInfo(tz or "Asia/Kolkata")


def org_today(db: Session, org_id: uuid.UUID, now: datetime | None = None) -> date:
    return (now or now_utc()).astimezone(org_tz(db, org_id)).date()
