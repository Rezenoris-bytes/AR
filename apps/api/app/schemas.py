import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.validation import normalize_phone_in


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OrgOut(ORM):
    id: uuid.UUID
    name: str
    created_at: datetime


class MembershipOut(BaseModel):
    org: OrgOut
    role: str


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    memberships: list[MembershipOut]


class OrgCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)


class DevTokenIn(BaseModel):
    email: EmailStr


class TokenOut(BaseModel):
    access_token: str


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    role: str


# ---- customers
class CustomerBase(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    phone_e164: str | None = None
    email: EmailStr | None = None
    gstin: str | None = Field(default=None, max_length=15)
    language: str = Field(default="en", pattern=r"^[a-z]{2}$")
    whatsapp_opt_in: bool = False
    opt_in_source: str | None = None
    call_opt_in: bool = False

    @field_validator("phone_e164")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return normalize_phone_in(v)


class CustomerCreate(CustomerBase):
    pass


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    phone_e164: str | None = None
    email: EmailStr | None = None
    gstin: str | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    whatsapp_opt_in: bool | None = None
    opt_in_source: str | None = None
    call_opt_in: bool | None = None

    @field_validator("phone_e164")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return normalize_phone_in(v)


class CustomerOut(ORM):
    id: uuid.UUID
    name: str
    phone_e164: str | None
    email: str | None
    gstin: str | None
    language: str
    whatsapp_opt_in: bool
    opt_in_at: datetime | None
    opt_in_source: str | None
    call_opt_in: bool
    source: str
    created_at: datetime


# ---- invoices
class InvoiceCreate(BaseModel):
    customer_id: uuid.UUID
    number: str = Field(min_length=1, max_length=100)
    issue_date: date
    due_date: date
    amount_paise: int = Field(ge=0)

    @model_validator(mode="after")
    def _dates(self):
        if self.due_date < self.issue_date:
            raise ValueError("due_date before issue_date")
        return self


class InvoiceUpdate(BaseModel):
    due_date: date | None = None
    paused_until: date | None = None
    status: str | None = Field(default=None, pattern=r"^(disputed|written_off|pending)$")


class InvoiceOut(ORM):
    id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str | None = None
    number: str
    issue_date: date
    due_date: date
    amount_paise: int
    amount_paid_paise: int
    outstanding_paise: int
    status: str
    payment_link_url: str | None
    paused_until: date | None
    source: str
    created_at: datetime


class InteractionOut(ORM):
    id: uuid.UUID
    customer_id: uuid.UUID
    invoice_id: uuid.UUID | None
    channel: str
    direction: str
    content: str | None
    template_name: str | None
    status: str
    intent: str | None
    intent_confidence: float | None
    needs_human: bool
    created_at: datetime


class AuditOut(ORM):
    id: int
    user_id: uuid.UUID | None
    action: str
    entity: str
    entity_id: str | None
    before: dict | None
    after: dict | None
    created_at: datetime


class Page[T](BaseModel):
    items: list[T]
    total: int


class ImportOut(ORM):
    id: uuid.UUID
    kind: str
    source: str
    filename: str | None
    status: str
    total_rows: int
    processed_rows: int
    error_rows: int
    created_rows: int
    updated_rows: int
    error_message: str | None
    has_error_report: bool = False
    meta: dict = {}
    created_at: datetime
    finished_at: datetime | None

    @model_validator(mode="before")
    @classmethod
    def _flag(cls, v):
        if hasattr(v, "error_report_path"):
            return {**{k: getattr(v, k) for k in cls.model_fields if hasattr(v, k)},
                    "has_error_report": bool(v.error_report_path),
                    "meta": {k: x for k, x in (v.meta or {}).items() if k in ("first_errors", "zoho")}}
        return v
