"""Per-org configuration: settings, reminder schedule, message templates."""
import uuid
from datetime import date

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit import audit, snapshot
from app.deps import Admin, Viewer
from app.models import MessageTemplate, Organization, OrgSettings, ReminderRule
from app.schemas import (
    MessageTemplateIn,
    MessageTemplateOut,
    MessageTemplateUpdate,
    OrgSettingsOut,
    OrgSettingsUpdate,
    ReminderRuleIn,
    ReminderRuleOut,
    ReminderRuleUpdate,
    TemplatePreviewIn,
    TemplatePreviewOut,
    TemplateVariable,
)
from app.services.templating import SAMPLE, VARIABLES, render, unknown_variables, variables_in

router = APIRouter(tags=["settings"])
SETTINGS_FIELDS = tuple(OrgSettingsOut.model_fields)


def org_settings(t) -> OrgSettings:
    s = t.db.get(OrgSettings, t.org_id)
    if s is None:  # orgs created before settings existed
        s = OrgSettings(org_id=t.org_id)
        t.db.add(s)
        t.db.flush()
        t.db.refresh(s)
    return s


@router.get("/settings", response_model=OrgSettingsOut)
def get_settings_(t: Viewer) -> OrgSettings:
    return org_settings(t)


@router.patch("/settings", response_model=OrgSettingsOut)
def update_settings(body: OrgSettingsUpdate, t: Admin) -> OrgSettings:
    s = org_settings(t)
    before = snapshot(s, SETTINGS_FIELDS)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is None and k not in ("business_display_name",):
            continue
        setattr(s, k, v)
    if s.send_window_start >= s.send_window_end:
        raise HTTPException(422, "Send window start must be before its end")
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="org_settings",
          entity_id=t.org_id, before=before, after=snapshot(s, SETTINGS_FIELDS))
    t.db.refresh(s)
    return s


# ---------------------------------------------------------------- reminder rules
def _rule(t, rule_id: uuid.UUID) -> ReminderRule:
    r = t.db.scalar(select(ReminderRule).where(ReminderRule.id == rule_id, ReminderRule.org_id == t.org_id))
    if r is None:
        raise HTTPException(404, "Rule not found")
    return r


def _check_template_exists(t, name: str) -> None:
    if t.db.scalar(select(MessageTemplate.id).where(MessageTemplate.org_id == t.org_id,
                                                    MessageTemplate.name == name).limit(1)) is None:
        raise HTTPException(422, f"No message template named {name!r}")


@router.get("/reminder-rules", response_model=list[ReminderRuleOut])
def list_rules(t: Viewer) -> list[ReminderRule]:
    return t.db.scalars(select(ReminderRule).where(ReminderRule.org_id == t.org_id)
                        .order_by(ReminderRule.offset_days)).all()


@router.post("/reminder-rules", response_model=ReminderRuleOut, status_code=201)
def create_rule(body: ReminderRuleIn, t: Admin) -> ReminderRule:
    _check_template_exists(t, body.template_name)
    r = ReminderRule(org_id=t.org_id, **body.model_dump())
    t.db.add(r)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="reminder_rule",
          entity_id=r.id, after=body.model_dump())
    t.db.refresh(r)
    return r


@router.patch("/reminder-rules/{rule_id}", response_model=ReminderRuleOut)
def update_rule(rule_id: uuid.UUID, body: ReminderRuleUpdate, t: Admin) -> ReminderRule:
    r = _rule(t, rule_id)
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "template_name" in data:
        _check_template_exists(t, data["template_name"])
    fields = ("offset_days", "template_name", "active")
    before = snapshot(r, fields)
    for k, v in data.items():
        setattr(r, k, v)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="reminder_rule",
          entity_id=r.id, before=before, after=snapshot(r, fields))
    t.db.refresh(r)
    return r


@router.delete("/reminder-rules/{rule_id}", status_code=204)
def delete_rule(rule_id: uuid.UUID, t: Admin) -> None:
    r = _rule(t, rule_id)
    before = snapshot(r, ("offset_days", "template_name", "active"))
    t.db.delete(r)
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="reminder_rule",
          entity_id=rule_id, before=before)


# ---------------------------------------------------------------- message templates
def _template(t, template_id: uuid.UUID) -> MessageTemplate:
    m = t.db.scalar(select(MessageTemplate).where(MessageTemplate.id == template_id,
                                                  MessageTemplate.org_id == t.org_id))
    if m is None:
        raise HTTPException(404, "Template not found")
    return m


def _validate_body(body: str, param_order: list[str] | None) -> None:
    bad = unknown_variables(body)
    if bad:
        raise HTTPException(422, f"Unknown variables: {', '.join(bad)}. Allowed: {', '.join(VARIABLES)}")
    if param_order and any(p not in VARIABLES for p in param_order):
        raise HTTPException(422, "param_order may only contain known variables")


@router.get("/message-templates/variables", response_model=list[TemplateVariable])
def template_variables(t: Viewer) -> list[TemplateVariable]:
    return [TemplateVariable(name=k, description=v) for k, v in VARIABLES.items()]


@router.post("/message-templates/preview", response_model=TemplatePreviewOut)
def preview_template(body: TemplatePreviewIn, t: Viewer) -> TemplatePreviewOut:
    s = org_settings(t)
    org = t.db.get(Organization, t.org_id)
    ctx = SAMPLE.as_dict(date(2026, 12, 5))
    ctx["business_name"] = s.business_display_name or org.name
    return TemplatePreviewOut(text=render(body.body, ctx), unknown_variables=unknown_variables(body.body))


@router.get("/message-templates", response_model=list[MessageTemplateOut])
def list_templates(t: Viewer) -> list[MessageTemplate]:
    return t.db.scalars(select(MessageTemplate).where(MessageTemplate.org_id == t.org_id)
                        .order_by(MessageTemplate.name, MessageTemplate.language)).all()


@router.post("/message-templates", response_model=MessageTemplateOut, status_code=201)
def create_template(body: MessageTemplateIn, t: Admin) -> MessageTemplate:
    _validate_body(body.body, body.param_order)
    data = body.model_dump()
    if data["param_order"] is None:
        data["param_order"] = variables_in(body.body)
    m = MessageTemplate(org_id=t.org_id, **data)
    t.db.add(m)
    try:
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "A template with this name and language already exists") from e
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="message_template",
          entity_id=m.id, after=data)
    t.db.refresh(m)
    return m


@router.patch("/message-templates/{template_id}", response_model=MessageTemplateOut)
def update_template(template_id: uuid.UUID, body: MessageTemplateUpdate, t: Admin) -> MessageTemplate:
    m = _template(t, template_id)
    data = body.model_dump(exclude_unset=True)
    _validate_body(data.get("body", m.body), data.get("param_order"))
    fields = ("body", "wa_template_name", "wa_language_code", "param_order")
    before = snapshot(m, fields)
    for k, v in data.items():
        setattr(m, k, v)
    if "body" in data and "param_order" not in data:
        m.param_order = variables_in(m.body)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="message_template",
          entity_id=m.id, before=before, after=snapshot(m, fields))
    t.db.refresh(m)
    return m


@router.delete("/message-templates/{template_id}", status_code=204)
def delete_template(template_id: uuid.UUID, t: Admin) -> None:
    m = _template(t, template_id)
    others = t.db.scalar(select(MessageTemplate.id).where(
        MessageTemplate.org_id == t.org_id, MessageTemplate.name == m.name, MessageTemplate.id != m.id).limit(1))
    in_use = t.db.scalar(select(ReminderRule.id).where(
        ReminderRule.org_id == t.org_id, ReminderRule.template_name == m.name).limit(1))
    if in_use and not others:
        raise HTTPException(409, "A reminder rule uses this template; change the rule first")
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="message_template",
          entity_id=m.id, before=snapshot(m, ("name", "language", "body")))
    t.db.delete(m)
