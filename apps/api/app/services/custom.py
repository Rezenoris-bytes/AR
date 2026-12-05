"""Org-defined custom fields: definitions, value validation, list filters.

Values live in the ``custom`` JSONB column as strings (numbers as canonical decimal
strings, dates as ISO yyyy-mm-dd) so they never pass through floats. ``tags`` fields hold
a JSON array of strings ("South", "Key account"), matched case-insensitively.
"""
import re
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import exists, func, literal, select
from sqlalchemy.orm import Session

from app.models import CustomField
from app.services.parsing import is_blank, parse_date

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,49}$")
MAX_TEXT = 1000
MAX_TAGS = 20
MAX_TAG_LEN = 50
TAG_SPLIT = re.compile(r"[,;\n|]")


def slugify(label: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    if not s or not s[0].isalpha():
        s = f"f_{s}"
    return s[:50]


def definitions(db: Session, org_id: uuid.UUID, entity: str) -> dict[str, CustomField]:
    rows = db.scalars(select(CustomField).where(CustomField.org_id == org_id, CustomField.entity == entity)
                      .order_by(CustomField.position, CustomField.label))
    return {f.key: f for f in rows}


def clean_tags(f: CustomField, v) -> list[str] | None:
    """A list, or one cell like "South, Key account". Dedupes ignoring case; keeps first spelling."""
    items = v if isinstance(v, list) else TAG_SPLIT.split(str(v))
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        if raw is None:
            continue
        s = str(raw).strip()
        if not s:
            continue
        if f.options:
            match = next((o for o in f.options if o.lower() == s.lower()), None)
            if match is None:
                raise ValueError(f"{f.label}: {s!r} is not one of {', '.join(f.options)}")
            s = match
        if len(s) > MAX_TAG_LEN:
            raise ValueError(f"{f.label}: tag longer than {MAX_TAG_LEN} characters")
        if s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    if len(out) > MAX_TAGS:
        raise ValueError(f"{f.label}: more than {MAX_TAGS} tags")
    return out or None


def clean_value(f: CustomField, v) -> str | list[str] | None:
    """Validate one value (from JSON or an Excel cell). Returns the stored value or None to clear."""
    if f.type == "tags":
        return None if v is None or (not isinstance(v, list) and is_blank(v)) else clean_tags(f, v)
    if v is None or is_blank(v):
        return None
    if isinstance(v, list):
        raise ValueError(f"{f.label}: expected one value, got a list")
    if f.type == "number":
        raw = repr(v) if isinstance(v, float) else str(v).replace(",", "").strip()
        try:
            d = Decimal(raw)
        except InvalidOperation as e:
            raise ValueError(f"{f.label}: not a number ({v!r})") from e
        if not d.is_finite():
            raise ValueError(f"{f.label}: not a number ({v!r})")
        s = format(d.normalize(), "f")
        return s
    if f.type == "date":
        if isinstance(v, str):
            try:
                return date.fromisoformat(v.strip()).isoformat()
            except ValueError:
                pass
        try:
            return parse_date(v).isoformat()
        except ValueError as e:
            raise ValueError(f"{f.label}: {e}") from e
    s = (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)).strip()
    if f.type == "select":
        match = next((o for o in f.options or [] if o.lower() == s.lower()), None)
        if match is None:
            raise ValueError(f"{f.label}: {s!r} is not one of {', '.join(f.options or [])}")
        return match
    if len(s) > MAX_TEXT:
        raise ValueError(f"{f.label}: longer than {MAX_TEXT} characters")
    return s


def merge_custom(defs: dict[str, CustomField], current: dict | None, changes: dict) -> dict:
    """Apply ``changes`` (key -> value|None) to ``current``. Unknown keys are rejected."""
    unknown = [k for k in changes if k not in defs]
    if unknown:
        raise ValueError(f"Unknown custom fields: {', '.join(unknown)}")
    out = dict(current or {})
    for k, v in changes.items():
        cleaned = clean_value(defs[k], v)
        if cleaned is None:
            out.pop(k, None)
        else:
            out[k] = cleaned
    return out


def parse_filters(raw: list[str] | None) -> dict[str, str]:
    """``cf=branch:Chennai`` query params -> {"branch": "Chennai"}."""
    out = {}
    for item in raw or []:
        k, sep, v = item.partition(":")
        if sep and KEY_RE.match(k):
            out[k] = v
    return out


def filter_clauses(column, filters: dict[str, str], defs: dict[str, CustomField] | None = None):
    """Case-insensitive match on custom values; empty value means 'not set'.
    For ``tags`` fields the record matches when ANY of its tags equals the value."""
    clauses = []
    for k, v in filters.items():
        if v == "":
            clauses.append(~column.has_key(k))
        elif defs and k in defs and defs[k].type == "tags":
            elem = func.jsonb_array_elements_text(column[k]).table_valued("value").alias()
            clauses.append(exists(select(literal(1)).select_from(elem)
                                  .where(func.lower(elem.c.value) == v.lower())))
        else:
            clauses.append(column[k].astext.ilike(v.replace("%", r"\%").replace("_", r"\_")))
    return clauses


def values_of(f: CustomField, stored) -> list[str]:
    """Stored value -> list of group labels (tags give several, others one)."""
    if stored is None or stored == "" or stored == []:
        return []
    return [str(x) for x in stored] if isinstance(stored, list) else [str(stored)]
