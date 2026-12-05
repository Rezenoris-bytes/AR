import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app import storage
from app.config import get_settings
from app.deps import Member, Viewer
from app.models import Import
from app.schemas import ImportOut, Page
from app.services.custom import definitions
from app.services.imports import best_sheet, list_sheets, preview, read_table
from app.services.parsing import CUSTOM_PREFIX, CUSTOMER_PREFIX, FIELDS, LABELS, REQUIRED, suggest_mapping

router = APIRouter(prefix="/imports", tags=["imports"])


class ImportDetail(ImportOut):
    columns: list[str] = []
    preview: list[list[str | None]] = []
    suggested_mapping: dict[str, str | None] = {}
    fields: list[str] = []
    field_labels: dict[str, str] = {}
    required: list[str] = []
    sheets: list[str] = []
    sheet: str | None = None


class StartIn(BaseModel):
    mapping: dict[str, str | None]


class SheetIn(BaseModel):
    sheet: str


def _entity(kind: str) -> str:
    return "customer" if kind == "customers" else "invoice"


def _custom_labels(t, kind: str) -> dict[str, str]:
    return {k: f.label for k, f in definitions(t.db, t.org_id, _entity(kind)).items()}


def _customer_labels(t, kind: str) -> dict[str, str]:
    """Invoice imports may also fill customer fields (trackers have one row per invoice)."""
    return {k: f.label for k, f in definitions(t.db, t.org_id, "customer").items()} if kind == "invoices" else {}


def _allowed_custom(t, kind: str) -> list[str]:
    return ([CUSTOM_PREFIX + k for k in _custom_labels(t, kind)]
            + [CUSTOMER_PREFIX + k for k in _customer_labels(t, kind)])


def _detail(t, imp: Import) -> ImportDetail:
    m = imp.meta or {}
    custom = _custom_labels(t, imp.kind)
    fields = list(FIELDS.get(imp.kind, {})) + _allowed_custom(t, imp.kind)
    labels = {f: LABELS.get(f, f) for f in FIELDS.get(imp.kind, {})} | {
        CUSTOM_PREFIX + k: f"{v} (custom)" for k, v in custom.items()} | {
        CUSTOMER_PREFIX + k: f"Customer: {v} (custom)" for k, v in _customer_labels(t, imp.kind).items()}
    return ImportDetail.model_validate({
        **ImportOut.model_validate(imp).model_dump(),
        "columns": m.get("columns", []), "preview": m.get("preview", []),
        "suggested_mapping": m.get("suggested_mapping", {}),
        "fields": fields, "field_labels": labels, "required": list(REQUIRED.get(imp.kind, ())),
        "sheets": m.get("sheets", []), "sheet": m.get("sheet"),
    })


def _read(t, imp: Import, data: bytes, sheet: str | None) -> None:
    try:
        columns, rows = read_table(data, imp.filename, imp.kind, sheet)
    except Exception as e:
        raise HTTPException(422, f"Could not read file: {e}") from e
    if not columns:
        raise HTTPException(422, "No header row found")
    imp.total_rows = len(rows)
    imp.meta = {**(imp.meta or {}), "sheet": sheet, "columns": columns, "preview": preview(rows),
                "suggested_mapping": suggest_mapping(imp.kind, columns, _custom_labels(t, imp.kind),
                                                     _customer_labels(t, imp.kind))}


def _get(t, import_id: uuid.UUID) -> Import:
    imp = t.db.scalar(select(Import).where(Import.id == import_id, Import.org_id == t.org_id))
    if imp is None:
        raise HTTPException(404, "Import not found")
    return imp


@router.post("", response_model=ImportDetail, status_code=201)
async def upload(t: Member, file: UploadFile = File(...), kind: str = Form("invoices"),
                 sheet: str | None = Form(None)) -> ImportDetail:
    if kind not in ("customers", "invoices"):
        raise HTTPException(422, "kind must be customers or invoices")
    name = (file.filename or "upload").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext not in ("xlsx", "xlsm", "csv", "txt"):
        raise HTTPException(422, "Upload an .xlsx or .csv file")
    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File larger than {get_settings().max_upload_mb} MB")
    try:
        sheets = list_sheets(data, name)
    except Exception as e:
        raise HTTPException(422, f"Could not read file: {e}") from e
    if sheet and sheet not in sheets:
        raise HTTPException(422, f"No sheet named {sheet!r}")
    imp = Import(org_id=t.org_id, created_by=t.user_id, kind=kind,
                 source="csv" if ext in ("csv", "txt") else "excel", filename=name[:300], status="mapping",
                 meta={"sheets": sheets})
    _read(t, imp, data, sheet or best_sheet(data, name, kind, sheets))
    t.db.add(imp)
    t.db.flush()
    imp.storage_path = storage.org_path(t.org_id, "imports", str(imp.id), f"source.{ext}")
    storage.write_bytes(imp.storage_path, data)
    t.db.flush()
    return _detail(t, imp)


@router.post("/{import_id}/sheet", response_model=ImportDetail)
def choose_sheet(import_id: uuid.UUID, body: SheetIn, t: Member) -> ImportDetail:
    """Re-read the uploaded workbook from another tab (e.g. WHOLE instead of SUMMARY)."""
    imp = _get(t, import_id)
    if imp.status != "mapping":
        raise HTTPException(409, f"Import is {imp.status}")
    if body.sheet not in (imp.meta or {}).get("sheets", []):
        raise HTTPException(422, f"No sheet named {body.sheet!r}")
    storage.assert_org_path(t.org_id, imp.storage_path)
    _read(t, imp, storage.read_bytes(imp.storage_path), body.sheet)
    t.db.flush()
    return _detail(t, imp)


@router.post("/{import_id}/start", response_model=ImportDetail)
def start(import_id: uuid.UUID, body: StartIn, t: Member) -> ImportDetail:
    from app.worker import process_import

    imp = _get(t, import_id)
    if imp.status != "mapping":
        raise HTTPException(409, f"Import is {imp.status}")
    columns = (imp.meta or {}).get("columns", [])
    allowed = set(FIELDS[imp.kind]) | set(_allowed_custom(t, imp.kind))
    mapping = {f: c for f, c in body.mapping.items() if f in allowed and c}
    bad = [c for c in mapping.values() if c not in columns]
    if bad:
        raise HTTPException(422, f"Unknown columns: {bad}")
    missing = [f for f in REQUIRED[imp.kind] if f not in mapping]
    if imp.kind == "invoices" and not ({"amount", "outstanding"} & mapping.keys()):
        missing.append("amount or outstanding")
    if imp.kind == "invoices" and not ({"due_date", "credit_days"} & mapping.keys()):
        missing.append("due_date or credit_days")
    if missing:
        raise HTTPException(422, f"Map required fields: {', '.join(missing)}")
    imp.column_mapping, imp.status = mapping, "queued"
    t.db.commit()  # the worker must see the queued row
    process_import.delay(org_id=str(t.org_id), import_id=str(imp.id))
    t.db.refresh(imp)
    return _detail(t, imp)


@router.get("", response_model=Page[ImportOut])
def list_imports(t: Viewer, limit: int = 20) -> Page[ImportOut]:
    items = t.db.scalars(select(Import).where(Import.org_id == t.org_id)
                         .order_by(Import.created_at.desc()).limit(min(limit, 100))).all()
    return Page(items=items, total=len(items))


@router.get("/{import_id}", response_model=ImportDetail)
def get_import(import_id: uuid.UUID, t: Viewer) -> ImportDetail:
    return _detail(t, _get(t, import_id))


@router.get("/{import_id}/errors.csv", response_class=Response)
def error_report(import_id: uuid.UUID, t: Viewer) -> Response:
    imp = _get(t, import_id)
    if not imp.error_report_path:
        raise HTTPException(404, "No errors for this import")
    storage.assert_org_path(t.org_id, imp.error_report_path)
    return Response(storage.read_bytes(imp.error_report_path), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="import-{imp.id}-errors.csv"'})
