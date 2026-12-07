"""SQLAlchemy models. Money is always integer paise (BIGINT).

Every tenant table has ``org_id`` + an index starting with ``org_id`` and is
protected by Postgres RLS (see the initial migration).
"""

import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("owner", "admin", "member", "viewer")
INVOICE_STATUSES = ("pending", "partially_paid", "paid", "disputed", "written_off")
SOURCES = ("excel", "csv", "zoho", "tally", "manual")
CHANNELS = ("whatsapp", "voice", "sms", "email")
PAYMENT_SOURCES = ("razorpay", "bank", "zoho", "tally", "manual", "excel", "csv")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    pass


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)


def created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


# ---------------------------------------------------------------- identity
class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = created()


class User(Base):
    """id = the auth provider's user id (Supabase ``sub``)."""

    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    full_name: Mapped[str | None] = mapped_column(String(200))
    is_superadmin: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = created()


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id"),
        CheckConstraint(_in("role", ROLES), name="role_valid"),
        Index("ix_memberships_user", "user_id"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = created()


class OrgSettings(Base):
    __tablename__ = "org_settings"
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    timezone: Mapped[str] = mapped_column(String(64), server_default="Asia/Kolkata")
    send_window_start: Mapped[time] = mapped_column(Time, server_default=text("'10:00'"))
    send_window_end: Mapped[time] = mapped_column(Time, server_default=text("'19:00'"))
    skip_sundays: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    default_language: Mapped[str] = mapped_column(String(8), server_default="en")
    business_display_name: Mapped[str | None] = mapped_column(String(200))
    reminders_mode: Mapped[str] = mapped_column(String(10), server_default="dry_run")  # off|dry_run|live
    max_messages_per_minute: Mapped[int] = mapped_column(Integer, server_default=text("30"))
    aging_buckets: Mapped[list] = mapped_column(JSONB, server_default=text("'[30, 60, 90]'::jsonb"))
    ai_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    ai_confidence_threshold: Mapped[float] = mapped_column(Float, server_default=text("0.7"))
    auto_reply: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    updated_at: Mapped[datetime] = updated()


class OrgIntegration(Base):
    """Per-org connection to Zoho Books / WhatsApp / Razorpay.

    ``external_account_id`` is the trusted key webhooks use to find the org
    (Zoho organization_id, WhatsApp phone_number_id, ...). Credentials are
    Fernet-encrypted and never returned by the API.
    """

    __tablename__ = "org_integrations"
    __table_args__ = (
        UniqueConstraint("org_id", "provider"),
        UniqueConstraint("provider", "external_account_id"),
        CheckConstraint(_in("provider", ("zoho_books", "whatsapp", "razorpay")), name="provider_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    external_account_id: Mapped[str | None] = mapped_column(String(100))
    encrypted_credentials: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(20), server_default="active")
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


# ---------------------------------------------------------------- receivables
class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        Index("ix_customers_org_name", "org_id", "name"),
        Index("ix_customers_org_phone", "org_id", "phone_e164"),
        Index(
            "uq_customers_org_source_ext",
            "org_id",
            "source",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(320))
    gstin: Mapped[str | None] = mapped_column(String(15))
    language: Mapped[str] = mapped_column(String(8), server_default="en")
    whatsapp_opt_in: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    opt_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opt_in_source: Mapped[str | None] = mapped_column(String(50))
    call_opt_in: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))  # org-defined fields
    source: Mapped[str] = mapped_column(String(20), server_default="manual")
    external_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("org_id", "number"),
        Index("ix_invoices_org_status_due", "org_id", "status", "due_date"),
        Index("ix_invoices_org_customer", "org_id", "customer_id"),
        Index(
            "uq_invoices_org_source_ext",
            "org_id",
            "source",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
        CheckConstraint("amount_paise >= 0", name="amount_nonneg"),
        CheckConstraint("amount_paid_paise >= 0", name="paid_nonneg"),
        CheckConstraint(_in("status", INVOICE_STATUSES), name="status_valid"),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    number: Mapped[str] = mapped_column(String(100), nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_paid_paise: Mapped[int] = mapped_column(BigInteger, server_default=text("0"), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), server_default="INR")
    status: Mapped[str] = mapped_column(String(20), server_default="pending", nullable=False)
    payment_link_id: Mapped[str | None] = mapped_column(String(100))
    payment_link_url: Mapped[str | None] = mapped_column(Text)
    paused_until: Mapped[date | None] = mapped_column(Date)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))  # org-defined fields
    source: Mapped[str] = mapped_column(String(20), server_default="manual")
    external_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        Index("ix_payments_org_invoice", "org_id", "invoice_id"),
        UniqueConstraint("org_id", "source", "external_ref"),
        CheckConstraint("amount_paise > 0", name="amount_pos"),
        CheckConstraint(_in("source", PAYMENT_SOURCES), name="source_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="SET NULL")
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL")
    )
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(100))
    match_confidence: Mapped[float | None] = mapped_column(Float)
    raw: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created()


class ReminderRule(Base):
    __tablename__ = "reminder_rules"
    __table_args__ = (
        Index("ix_reminder_rules_org", "org_id", "active"),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    offset_days: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(20), server_default="whatsapp")
    template_name: Mapped[str] = mapped_column(String(100), nullable=False)
    language: Mapped[str] = mapped_column(String(8), server_default="en")
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = created()


class Interaction(Base):
    """Every message/call on every channel. Voice lands here later unchanged."""

    __tablename__ = "interactions"
    __table_args__ = (
        Index("ix_interactions_org_customer_time", "org_id", "customer_id", "created_at"),
        Index("ix_interactions_org_invoice", "org_id", "invoice_id"),
        Index("ix_interactions_external", "external_id"),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint(_in("direction", ("out", "in")), name="direction_valid"),
        CheckConstraint(
            _in("status", ("queued", "sent", "delivered", "read", "failed", "received", "dry_run", "skipped")),
            name="status_valid",
        ),
        CheckConstraint(
            "intent IS NULL OR " + _in("intent", ("promise", "dispute", "paid_claim", "question", "other")),
            name="intent_valid",
        ),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="SET NULL")
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)
    content: Mapped[str | None] = mapped_column(Text)
    template_name: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    intent: Mapped[str | None] = mapped_column(String(20))
    intent_confidence: Mapped[float | None] = mapped_column(Float)
    needs_human: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    external_id: Mapped[str | None] = mapped_column(String(200))  # e.g. WhatsApp wamid
    dedupe_key: Mapped[str | None] = mapped_column(String(200))  # invoice+rule+date for sends
    meta: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = created()


Index(
    "uq_interactions_org_dedupe",
    Interaction.org_id,
    Interaction.dedupe_key,
    unique=True,
    postgresql_where=text("dedupe_key IS NOT NULL"),
)


class Promise(Base):
    __tablename__ = "promises"
    __table_args__ = (
        Index("ix_promises_org_status_date", "org_id", "status", "promised_date"),
        CheckConstraint(_in("status", ("open", "kept", "missed", "cancelled")), name="status_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("interactions.id", ondelete="SET NULL")
    )
    promised_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_paise: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    created_at: Mapped[datetime] = created()


class Dispute(Base):
    __tablename__ = "disputes"
    __table_args__ = (
        Index("ix_disputes_org_status", "org_id", "status"),
        CheckConstraint(_in("status", ("open", "resolved")), name="status_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("interactions.id", ondelete="SET NULL")
    )
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    resolution: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Import(Base):
    __tablename__ = "imports"
    __table_args__ = (
        Index("ix_imports_org_created", "org_id", "created_at"),
        CheckConstraint(_in("kind", ("customers", "invoices")), name="kind_valid"),
        CheckConstraint(_in("source", ("excel", "csv", "zoho")), name="source_valid"),
        CheckConstraint(
            _in("status", ("uploaded", "mapping", "queued", "running", "done", "failed")),
            name="status_valid",
        ),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(300))
    storage_path: Mapped[str | None] = mapped_column(Text)  # orgs/{org_id}/imports/...
    status: Mapped[str] = mapped_column(String(20), server_default="uploaded")
    column_mapping: Mapped[dict | None] = mapped_column(JSONB)
    total_rows: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    processed_rows: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error_rows: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error_report_path: Mapped[str | None] = mapped_column(Text)
    created_rows: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    updated_rows: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    meta: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))  # columns, preview, zoho stats
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    """Append-only: app_user has SELECT + INSERT only (no UPDATE/DELETE)."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_org_created", "org_id", "created_at"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    org_id: Mapped[uuid.UUID] = org_fk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    entity: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(100))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created()


# ---------------------------------------------------------------- customisation
class CustomField(Base):
    """Org-defined columns (e.g. Branch, Salesperson, Remarks) on invoices or customers."""

    __tablename__ = "custom_fields"
    __table_args__ = (
        UniqueConstraint("org_id", "entity", "key"),
        CheckConstraint(_in("entity", ("invoice", "customer")), name="entity_valid"),
        CheckConstraint(_in("type", ("text", "number", "date", "select", "tags")), name="type_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    entity: Mapped[str] = mapped_column(String(20), nullable=False)
    key: Mapped[str] = mapped_column(String(50), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(String(20), server_default="text")
    options: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    show_in_list: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created_at: Mapped[datetime] = created()


class SavedView(Base):
    """Named filters shown in the sidebar, like the tabs of an Excel tracker (CHENNAI, CLOSED, ...)."""

    __tablename__ = "saved_views"
    __table_args__ = (UniqueConstraint("org_id", "name"),)
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    filters: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created()


class Note(Base):
    """Internal remarks on a customer or invoice (the CUST REMARKS column, but with history)."""

    __tablename__ = "notes"
    __table_args__ = (Index("ix_notes_org_customer_time", "org_id", "customer_id", "created_at"),)
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created()


class MessageTemplate(Base):
    """Editable message text per org + language, mapped to a Meta-approved WhatsApp template."""

    __tablename__ = "message_templates"
    __table_args__ = (UniqueConstraint("org_id", "name", "language"),)
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # referenced by reminder_rules.template_name
    language: Mapped[str] = mapped_column(String(8), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)  # {{customer_name}} {{amount}} ...
    wa_template_name: Mapped[str | None] = mapped_column(String(100))  # name approved in Meta
    wa_language_code: Mapped[str | None] = mapped_column(String(10))  # e.g. en, hi, en_US
    param_order: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


# Tables with a plain "org_id = current org" policy.
TENANT_TABLES = (
    "org_settings",
    "org_integrations",
    "customers",
    "invoices",
    "payments",
    "reminder_rules",
    "interactions",
    "promises",
    "disputes",
    "imports",
    "audit_logs",
    "custom_fields",
    "saved_views",
    "notes",
    "message_templates",
)


class OrgInvite(Base):
    """Link-based team invite. Only the SHA-256 of the link token is stored."""

    __tablename__ = "org_invites"
    __table_args__ = (Index("ix_org_invites_org", "org_id", "created_at"),)
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FollowUp(Base):
    """A dated follow-up task for a person on the team ("Call Sharma Traders on Monday")."""

    __tablename__ = "follow_ups"
    __table_args__ = (
        Index("ix_follow_ups_org_open", "org_id", "done_at", "due_date"),
        Index("ix_follow_ups_org_assignee", "org_id", "assigned_to", "due_date"),
        Index("ix_follow_ups_org_customer", "org_id", "customer_id"),
    )
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = org_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    done_note: Mapped[str | None] = mapped_column(Text)
