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
from app.services.imports import preview, read_table
from app.services.parsing import FIELDS, REQUIRED, suggest_mapping

router = APIRouter(prefix="/imports", tags=["imports"])


class ImportDetail(ImportOut):
    columns: list[str] = []
    preview: list[list[str | None]] = []
    suggested_mapping: dict[str, str | None] = {}
    fields: list[str] = []
    required: list[str] = []


class StartIn(BaseModel):
    mapping: dict[str, str | None]


def _detail(imp: Import) -> ImportDetail:
    m = imp.meta or {}
    return ImportDetail.model_validate({
        **ImportOut.model_validate(imp).model_dump(),
        "columns": m.get("columns", []), "preview": m.get("preview", []),
        "suggested_mapping": m.get("suggested_mapping", {}),
        "fields": list(FIELDS.get(imp.kind, {})), "required": list(REQUIRED.get(imp.kind, ())),
    })


def _get(t, import_id: uuid.UUID) -> Import:
    imp = t.db.scalar(select(Import).where(Import.id == import_id, Import.org_id == t.org_id))
    if imp is None:
        raise HTTPException(404, "Import not found")
    return imp


@router.post("", response_model=ImportDetail, status_code=201)
async def upload(t: Member, file: UploadFile = File(...), kind: str = Form("invoices")) -> ImportDetail:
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
        columns, rows = read_table(data, name, kind)
    except Exception as e:
        raise HTTPException(422, f"Could not read file: {e}") from e
    if not columns:
        raise HTTPException(422, "No header row found")
    imp = Import(org_id=t.org_id, created_by=t.user_id, kind=kind,
                 source="csv" if ext in ("csv", "txt") else "excel", filename=name[:300],
                 status="mapping", total_rows=len(rows))
    t.db.add(imp)
    t.db.flush()
    imp.storage_path = storage.org_path(t.org_id, "imports", str(imp.id), f"source.{ext}")
    storage.write_bytes(imp.storage_path, data)
    imp.meta = {"columns": columns, "preview": preview(rows), "suggested_mapping": suggest_mapping(kind, columns)}
    t.db.flush()
    return _detail(imp)


@router.post("/{import_id}/start", response_model=ImportDetail)
def start(import_id: uuid.UUID, body: StartIn, t: Member) -> ImportDetail:
    from app.worker import process_import

    imp = _get(t, import_id)
    if imp.status != "mapping":
        raise HTTPException(409, f"Import is {imp.status}")
    columns = (imp.meta or {}).get("columns", [])
    mapping = {f: c for f, c in body.mapping.items() if f in FIELDS[imp.kind] and c}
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
    return _detail(imp)


@router.get("", response_model=Page[ImportOut])
def list_imports(t: Viewer, limit: int = 20) -> Page[ImportOut]:
    items = t.db.scalars(select(Import).where(Import.org_id == t.org_id)
                         .order_by(Import.created_at.desc()).limit(min(limit, 100))).all()
    return Page(items=items, total=len(items))


@router.get("/{import_id}", response_model=ImportDetail)
def get_import(import_id: uuid.UUID, t: Viewer) -> ImportDetail:
    return _detail(_get(t, import_id))


@router.get("/{import_id}/errors.csv", response_class=Response)
def error_report(import_id: uuid.UUID, t: Viewer) -> Response:
    imp = _get(t, import_id)
    if not imp.error_report_path:
        raise HTTPException(404, "No errors for this import")
    storage.assert_org_path(t.org_id, imp.error_report_path)
    return Response(storage.read_bytes(imp.error_report_path), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="import-{imp.id}-errors.csv"'})
