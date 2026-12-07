import uuid
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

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


class PasswordLoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=200)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class TokenOut(BaseModel):
    access_token: str


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    role: str


class MemberRoleIn(BaseModel):
    role: str = Field(pattern="^(owner|admin|member|viewer)$")


class InviteIn(BaseModel):
    email: EmailStr
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")


class InviteOut(ORM):
    id: uuid.UUID
    email: str
    role: str
    created_at: datetime
    expires_at: datetime
    expired: bool = False


class InviteCreatedOut(BaseModel):
    invite: InviteOut
    link: str


class InvitePreviewOut(BaseModel):
    org_name: str
    email: str
    role: str
    status: str  # valid | expired | used | revoked


class InviteAcceptIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class LinkOut(BaseModel):
    link: str
    expires_at: datetime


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
    custom: dict[str, str | int | float | list[str] | None] = Field(default_factory=dict)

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
    custom: dict[str, str | int | float | list[str] | None] | None = None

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
    custom: dict = {}
    source: str
    created_at: datetime


# ---- invoices
class InvoiceCreate(BaseModel):
    customer_id: uuid.UUID
    number: str = Field(min_length=1, max_length=100)
    issue_date: date
    due_date: date
    amount_paise: int = Field(ge=0)
    payment_link_url: str | None = Field(default=None, max_length=1000)
    assigned_to: uuid.UUID | None = None
    custom: dict[str, str | int | float | list[str] | None] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _dates(self):
        if self.due_date < self.issue_date:
            raise ValueError("due_date before issue_date")
        return self


class InvoiceUpdate(BaseModel):
    due_date: date | None = None
    paused_until: date | None = None
    status: str | None = Field(default=None, pattern=r"^(disputed|written_off|pending)$")
    payment_link_url: str | None = Field(default=None, max_length=1000)
    assigned_to: uuid.UUID | None = None
    custom: dict[str, str | int | float | list[str] | None] | None = None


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
    assigned_to: uuid.UUID | None = None
    custom: dict = {}
    customer_custom: dict = {}
    days_overdue: int = 0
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


PUBLIC_META = ("first_errors", "zoho", "skipped", "payments")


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
                    "meta": {k: x for k, x in (v.meta or {}).items() if k in PUBLIC_META}}
        return v


# ---- settings & customisation
class OrgSettingsOut(ORM):
    timezone: str
    send_window_start: time
    send_window_end: time
    skip_sundays: bool
    default_language: str
    business_display_name: str | None
    reminders_mode: str
    max_messages_per_minute: int
    aging_buckets: list[int]
    ai_enabled: bool
    ai_confidence_threshold: float
    auto_reply: bool


class OrgSettingsUpdate(BaseModel):
    timezone: str | None = None
    send_window_start: time | None = None
    send_window_end: time | None = None
    skip_sundays: bool | None = None
    default_language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    business_display_name: str | None = Field(default=None, max_length=200)
    reminders_mode: str | None = Field(default=None, pattern=r"^(off|dry_run|live)$")
    max_messages_per_minute: int | None = Field(default=None, ge=1, le=1000)
    aging_buckets: list[int] | None = Field(default=None, min_length=1, max_length=8)
    ai_enabled: bool | None = None
    ai_confidence_threshold: float | None = Field(default=None, ge=0, le=1)
    auto_reply: bool | None = None

    @field_validator("aging_buckets")
    @classmethod
    def _buckets(cls, v):
        if v is not None and (any(b < 1 or b > 3650 for b in v) or v != sorted(set(v))):
            raise ValueError("aging buckets must be increasing whole days, e.g. [30, 60, 90]")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is not None:
            try:
                ZoneInfo(v)
            except Exception as e:
                raise ValueError(f"unknown timezone {v!r}") from e
        return v


class ReminderRuleIn(BaseModel):
    offset_days: int = Field(ge=-60, le=365)
    template_name: str = Field(min_length=1, max_length=100)
    channel: str = Field(default="whatsapp", pattern=r"^whatsapp$")
    active: bool = True


class ReminderRuleUpdate(BaseModel):
    offset_days: int | None = Field(default=None, ge=-60, le=365)
    template_name: str | None = Field(default=None, min_length=1, max_length=100)
    active: bool | None = None


class ReminderRuleOut(ORM):
    id: uuid.UUID
    offset_days: int
    channel: str
    template_name: str
    active: bool


class MessageTemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_]+$")
    language: str = Field(pattern=r"^[a-z]{2}$")
    body: str = Field(min_length=1, max_length=1024)
    wa_template_name: str | None = Field(default=None, max_length=100)
    wa_language_code: str | None = Field(default=None, max_length=10)
    param_order: list[str] | None = None


class MessageTemplateUpdate(BaseModel):
    body: str | None = Field(default=None, min_length=1, max_length=1024)
    wa_template_name: str | None = Field(default=None, max_length=100)
    wa_language_code: str | None = Field(default=None, max_length=10)
    param_order: list[str] | None = None


class MessageTemplateOut(ORM):
    id: uuid.UUID
    name: str
    language: str
    body: str
    wa_template_name: str | None
    wa_language_code: str | None
    param_order: list[str]
    updated_at: datetime


class TemplatePreviewIn(BaseModel):
    body: str = Field(max_length=1024)


class TemplatePreviewOut(BaseModel):
    text: str
    unknown_variables: list[str]


class TemplateVariable(BaseModel):
    name: str
    description: str


class CustomFieldIn(BaseModel):
    entity: str = Field(pattern=r"^(invoice|customer)$")
    label: str = Field(min_length=1, max_length=100)
    key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,49}$")
    type: str = Field(default="text", pattern=r"^(text|number|date|select|tags)$")
    options: list[str] = Field(default_factory=list, max_length=100)
    show_in_list: bool = True
    position: int = 0


class CustomFieldUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=100)
    options: list[str] | None = Field(default=None, max_length=100)
    show_in_list: bool | None = None
    position: int | None = None


class CustomFieldOut(ORM):
    id: uuid.UUID
    entity: str
    key: str
    label: str
    type: str
    options: list[str]
    show_in_list: bool
    position: int


class ViewFilters(BaseModel):
    """Same filters as GET /invoices. Saved as JSON; the server applies them for ?view_id=."""
    status: str | None = None
    open_only: bool = False
    overdue_only: bool = False
    q: str | None = None
    assigned_to: uuid.UUID | None = None
    min_days_overdue: int | None = Field(default=None, ge=0)
    max_days_overdue: int | None = Field(default=None, ge=0)
    custom: dict[str, str] = Field(default_factory=dict)
    customer_custom: dict[str, str] = Field(default_factory=dict)  # filter invoices by their customer's fields


class SavedViewIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    filters: ViewFilters = Field(default_factory=ViewFilters)
    position: int = 0


class SavedViewUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    filters: ViewFilters | None = None
    position: int | None = None


class SavedViewOut(ORM):
    id: uuid.UUID
    name: str
    filters: ViewFilters
    position: int


class NoteIn(BaseModel):
    customer_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    body: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def _target(self):
        if not (self.customer_id or self.invoice_id):
            raise ValueError("customer_id or invoice_id is required")
        return self


class NoteOut(ORM):
    id: uuid.UUID
    customer_id: uuid.UUID
    invoice_id: uuid.UUID | None
    user_id: uuid.UUID | None
    author_email: str | None = None
    body: str
    created_at: datetime


# ---- follow-up tasks

class FollowUpIn(BaseModel):
    customer_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=300)
    due_date: date
    assigned_to: uuid.UUID | None = None  # default: whoever creates it

    @model_validator(mode="after")
    def _needs_target(self):
        if not (self.customer_id or self.invoice_id):
            raise ValueError("customer_id or invoice_id is required")
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("title is required")
        return self


class FollowUpPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    due_date: date | None = None
    assigned_to: uuid.UUID | None = None
    done: bool | None = None
    done_note: str | None = Field(default=None, max_length=2000)


class FollowUpOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str
    invoice_id: uuid.UUID | None
    invoice_number: str | None
    title: str
    due_date: date
    assigned_to: uuid.UUID | None
    assignee_email: str | None
    created_at: datetime
    done_at: datetime | None
    done_note: str | None
    bucket: str  # overdue | today | upcoming | done


class FollowUpSummary(BaseModel):
    today: date
    overdue: int
    due_today: int
    upcoming: int
    mine_overdue: int
    mine_due_today: int
