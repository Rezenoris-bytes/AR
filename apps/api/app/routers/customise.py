"""Custom fields and saved views: make the app look like the org's own Excel tracker."""
import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit import audit, snapshot
from app.deps import Admin, Member, Viewer
from app.models import CustomField, SavedView
from app.schemas import (
    CustomFieldIn,
    CustomFieldOut,
    CustomFieldUpdate,
    SavedViewIn,
    SavedViewOut,
    SavedViewUpdate,
)
from app.services.custom import definitions, slugify

router = APIRouter(tags=["customisation"])
CF_FIELDS = ("entity", "key", "label", "type", "options", "show_in_list", "position")


def _clean_options(type_: str, options: list[str]) -> list[str]:
    opts = []
    for o in options:
        o = o.strip()[:100]
        if o and o.lower() not in (x.lower() for x in opts):
            opts.append(o)
    if type_ == "select" and not opts:
        raise HTTPException(422, "A select field needs at least one option")
    return opts if type_ in ("select", "tags") else []  # tags: options optional (empty = free tags)


@router.get("/custom-fields", response_model=list[CustomFieldOut])
def list_custom_fields(t: Viewer, entity: str | None = None) -> list[CustomField]:
    stmt = select(CustomField).where(CustomField.org_id == t.org_id)
    if entity:
        stmt = stmt.where(CustomField.entity == entity)
    return t.db.scalars(stmt.order_by(CustomField.entity, CustomField.position, CustomField.label)).all()


@router.post("/custom-fields", response_model=CustomFieldOut, status_code=201)
def create_custom_field(body: CustomFieldIn, t: Admin) -> CustomField:
    key = body.key or slugify(body.label)
    f = CustomField(org_id=t.org_id, entity=body.entity, key=key, label=body.label.strip(), type=body.type,
                    options=_clean_options(body.type, body.options), show_in_list=body.show_in_list,
                    position=body.position)
    t.db.add(f)
    try:
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, f"A {body.entity} field with key {key!r} already exists") from e
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="create", entity="custom_field",
          entity_id=f.id, after=snapshot(f, CF_FIELDS))
    t.db.refresh(f)
    return f


def _field(t, field_id: uuid.UUID) -> CustomField:
    f = t.db.scalar(select(CustomField).where(CustomField.id == field_id, CustomField.org_id == t.org_id))
    if f is None:
        raise HTTPException(404, "Custom field not found")
    return f


@router.patch("/custom-fields/{field_id}", response_model=CustomFieldOut)
def update_custom_field(field_id: uuid.UUID, body: CustomFieldUpdate, t: Admin) -> CustomField:
    f = _field(t, field_id)
    before = snapshot(f, CF_FIELDS)
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "options" in data:
        data["options"] = _clean_options(f.type, data["options"])
    for k, v in data.items():
        setattr(f, k, v)
    t.db.flush()
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="update", entity="custom_field",
          entity_id=f.id, before=before, after=snapshot(f, CF_FIELDS))
    t.db.refresh(f)
    return f


@router.delete("/custom-fields/{field_id}", status_code=204)
def delete_custom_field(field_id: uuid.UUID, t: Admin) -> None:
    """Removes the definition; stored values stay in the JSON (re-creating the key brings them back)."""
    f = _field(t, field_id)
    audit(t.db, org_id=t.org_id, user_id=t.user_id, action="delete", entity="custom_field",
          entity_id=f.id, before=snapshot(f, CF_FIELDS))
    t.db.delete(f)


# ---------------------------------------------------------------- saved views
def _check_view_filters(t, filters: dict) -> None:
    custom = filters.get("custom") or {}
    defs = definitions(t.db, t.org_id, "invoice")
    unknown = [k for k in custom if k not in defs]
    if unknown:
        raise HTTPException(422, f"Unknown custom fields: {', '.join(unknown)}")


@router.get("/saved-views", response_model=list[SavedViewOut])
def list_views(t: Viewer) -> list[SavedView]:
    return t.db.scalars(select(SavedView).where(SavedView.org_id == t.org_id)
                        .order_by(SavedView.position, SavedView.name)).all()


@router.post("/saved-views", response_model=SavedViewOut, status_code=201)
def create_view(body: SavedViewIn, t: Member) -> SavedView:
    filters = body.filters.model_dump(mode="json", exclude_defaults=True)
    _check_view_filters(t, filters)
    v = SavedView(org_id=t.org_id, name=body.name.strip(), filters=filters, position=body.position,
                  created_by=t.user_id)
    t.db.add(v)
    try:
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "A view with this name already exists") from e
    t.db.refresh(v)
    return v


def _view(t, view_id: uuid.UUID) -> SavedView:
    v = t.db.scalar(select(SavedView).where(SavedView.id == view_id, SavedView.org_id == t.org_id))
    if v is None:
        raise HTTPException(404, "View not found")
    return v


@router.patch("/saved-views/{view_id}", response_model=SavedViewOut)
def update_view(view_id: uuid.UUID, body: SavedViewUpdate, t: Member) -> SavedView:
    v = _view(t, view_id)
    if body.name is not None:
        v.name = body.name.strip()
    if body.position is not None:
        v.position = body.position
    if body.filters is not None:
        filters = body.filters.model_dump(mode="json", exclude_defaults=True)
        _check_view_filters(t, filters)
        v.filters = filters
    try:
        t.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "A view with this name already exists") from e
    t.db.refresh(v)
    return v


@router.delete("/saved-views/{view_id}", status_code=204)
def delete_view(view_id: uuid.UUID, t: Member) -> None:
    t.db.delete(_view(t, view_id))
