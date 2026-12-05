"""Excel/CSV import: read -> detect header -> preview/mapping -> process rows with row-level errors."""
import csv
import io
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit import audit
from app.models import Customer, Import, Invoice, Payment
from app.money import status_for
from app.services.custom import clean_value, definitions
from app.services.parsing import (
    CUSTOM_PREFIX,
    CUSTOMER_PREFIX,
    REQUIRED,
    cell_str,
    header_score,
    is_blank,
    parse_amount,
    parse_bool,
    parse_date,
    parse_phone,
    parse_status,
)

PREVIEW_ROWS = 5
BATCH = 500


MAX_UNZIPPED_BYTES = 250 * 1024 * 1024  # an honest 20 MB .xlsx unzips to well under this
MAX_ROWS = 50_000


def is_excel(filename: str) -> bool:
    return filename.lower().endswith((".xlsx", ".xlsm", ".xls"))


def check_workbook(data: bytes, filename: str) -> None:
    """Refuse files that would blow up memory when opened (zip bombs) before pandas/openpyxl touch them."""
    if filename.lower().endswith(".xls"):
        raise ValueError("Old .xls files are not supported. Open it in Excel and Save As .xlsx")
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
    except zipfile.BadZipFile as e:
        raise ValueError("This is not a valid .xlsx file") from e
    if len(infos) > 10_000 or sum(i.file_size for i in infos) > MAX_UNZIPPED_BYTES:
        raise ValueError("This workbook is too large to import. Split it or export only the needed sheet")


def list_sheets(data: bytes, filename: str) -> list[str]:
    if not is_excel(filename):
        return []
    check_workbook(data, filename)
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    try:
        return [ws.title for ws in wb.worksheets if ws.sheet_state == "visible"]
    finally:
        wb.close()


def best_sheet(data: bytes, filename: str, kind: str, sheets: list[str]) -> str | None:
    """Pick the tab that looks most like the requested data (e.g. WHOLE over SUMMARY)."""
    if len(sheets) <= 1:
        return sheets[0] if sheets else None
    frames = pd.read_excel(io.BytesIO(data), sheet_name=sheets, header=None, dtype=object, engine="openpyxl",
                           nrows=15)
    def score(name):
        rows = frames[name].astype(object).where(pd.notna(frames[name]), None).values.tolist()
        return max((header_score(kind, r) for r in rows), default=0)
    return max(sheets, key=lambda n: (score(n), -sheets.index(n)))


def read_table(data: bytes, filename: str, kind: str, sheet: str | None = None) -> tuple[list[str], list[list]]:
    """Return (columns, rows). Finds the header row in the first 15 rows (Tally exports have titles above)."""
    name = filename.lower()
    if is_excel(name):
        check_workbook(data, name)
        df = pd.read_excel(io.BytesIO(data), sheet_name=sheet or 0, header=None, dtype=object, engine="openpyxl")
    elif name.endswith((".csv", ".txt")):
        text = data.decode("utf-8-sig", errors="replace")
        df = pd.read_csv(io.StringIO(text), header=None, dtype=str, keep_default_na=False,
                         skip_blank_lines=False)
    else:
        raise ValueError("Upload an .xlsx or .csv file")
    if len(df) > MAX_ROWS + 15:
        raise ValueError(f"More than {MAX_ROWS:,} rows. Split the file and import it in parts")
    raw = df.astype(object).where(pd.notna(df), None).values.tolist()
    if not raw:
        raise ValueError("The file is empty")
    scan = raw[:15]
    best = max(range(len(scan)), key=lambda i: (header_score(kind, scan[i]), -i))
    if header_score(kind, scan[best]) == 0:
        best = next(i for i, r in enumerate(scan) if sum(not is_blank(c) for c in r) >= 2) if any(
            sum(not is_blank(c) for c in r) >= 2 for r in scan) else 0
    header = raw[best]
    keep = [i for i, h in enumerate(header) if not is_blank(h)]
    cols, seen = [], {}
    for i in keep:
        h = str(header[i]).strip()
        seen[h] = seen.get(h, 0) + 1
        cols.append(h if seen[h] == 1 else f"{h} ({seen[h]})")
    rows = [[r[i] if i < len(r) else None for i in keep] for r in raw[best + 1:]]
    rows = [r for r in rows if any(not is_blank(c) for c in r)]
    return cols, rows


def display(c) -> str:
    """Human-readable cell for previews and error reports (Indian date format)."""
    if is_blank(c):
        return ""
    if hasattr(c, "strftime"):
        return c.strftime("%d/%m/%Y")
    if isinstance(c, float) and c.is_integer():
        return str(int(c))
    return str(c)


def preview(rows: list[list]) -> list[list[str | None]]:
    return [[display(c) or None for c in r] for r in rows[:PREVIEW_ROWS]]


@dataclass
class Result:
    created: int = 0
    updated: int = 0
    skipped: int = 0
    payments: int = 0
    errors: list[tuple[int, list, str]] = field(default_factory=list)  # (row_no, raw, message)


class RowError(ValueError):
    pass


def _get(row: list, idx: dict[str, int], f: str):
    i = idx.get(f)
    return None if i is None else row[i]


def process(db: Session, imp: Import, columns: list[str], rows: list[list], progress=None) -> Result:
    mapping = (imp.column_mapping or {})
    idx = {f: columns.index(c) for f, c in mapping.items() if c and c in columns}
    entity = "customer" if imp.kind == "customers" else "invoice"
    defs = definitions(db, imp.org_id, entity)
    custom_idx = {k[len(CUSTOM_PREFIX):]: i for k, i in idx.items()
                  if k.startswith(CUSTOM_PREFIX) and k[len(CUSTOM_PREFIX):] in defs}
    cdefs = definitions(db, imp.org_id, "customer") if imp.kind == "invoices" else {}
    cust_idx = {k[len(CUSTOMER_PREFIX):]: i for k, i in idx.items()
                if k.startswith(CUSTOMER_PREFIX) and k[len(CUSTOMER_PREFIX):] in cdefs}
    idx = {k: i for k, i in idx.items() if not k.startswith((CUSTOM_PREFIX, CUSTOMER_PREFIX))}
    idx["__custom__"] = {k: (i, defs[k]) for k, i in custom_idx.items()}
    idx["__customer_custom__"] = {k: (i, cdefs[k]) for k, i in cust_idx.items()}
    missing = [f for f in REQUIRED[imp.kind] if f not in idx]
    if missing:
        raise ValueError(f"Map required columns: {', '.join(missing)}")
    if imp.kind == "invoices" and not ({"amount", "outstanding"} & idx.keys()):
        raise ValueError("Map an amount or outstanding column")
    fn = _process_customers if imp.kind == "customers" else _process_invoices
    return fn(db, imp, idx, rows, progress)


def _custom_values(row: list, idx: dict, which: str = "__custom__") -> dict:
    """Custom-field cells of this row; blank cells are not returned (re-import never erases values)."""
    out = {}
    for key, (i, f) in idx.get(which, {}).items():
        if not is_blank(row[i]):
            try:
                out[key] = clean_value(f, row[i])
            except ValueError as e:
                raise RowError(str(e)) from e
    return out


def _customer_cache(db: Session, org_id: uuid.UUID) -> dict[str, Customer]:
    return {c.name.strip().lower(): c for c in db.scalars(select(Customer).where(Customer.org_id == org_id))}


def _apply_customer_fields(c: Customer, row, idx, src: str, now: datetime) -> None:
    phone = parse_phone(_get(row, idx, "phone")) if "phone" in idx else None
    if phone:
        c.phone_e164 = phone
    if "email" in idx and cell_str(_get(row, idx, "email")):
        email = cell_str(_get(row, idx, "email"))
        if "@" not in email:
            raise RowError(f"invalid email {email!r}")
        c.email = email
    if "gstin" in idx and cell_str(_get(row, idx, "gstin")):
        g = cell_str(_get(row, idx, "gstin")).upper()
        if len(g) != 15:
            raise RowError(f"GSTIN must be 15 characters: {g!r}")
        c.gstin = g
    if "language" in idx and cell_str(_get(row, idx, "language")):
        lang = cell_str(_get(row, idx, "language")).lower()[:2]
        c.language = {"hi": "hi", "en": "en", "ta": "ta", "te": "te", "mr": "mr", "gu": "gu",
                      "kn": "kn", "bn": "bn", "ml": "ml"}.get(lang, "en")
    if "whatsapp_opt_in" in idx and parse_bool(_get(row, idx, "whatsapp_opt_in")) and not c.whatsapp_opt_in:
        c.whatsapp_opt_in, c.opt_in_at, c.opt_in_source = True, now, f"import:{src}"


def _process_customers(db, imp, idx, rows, progress) -> Result:
    res, cache, now = Result(), _customer_cache(db, imp.org_id), datetime.now(UTC)
    for n, row in enumerate(rows, start=1):
        try:
            name = cell_str(_get(row, idx, "name"))
            if not name:
                raise RowError("name is empty")
            c = cache.get(name.lower())
            is_new = c is None
            if is_new:
                c = Customer(org_id=imp.org_id, name=name[:300], source=imp.source)
            _apply_customer_fields(c, row, idx, imp.source, now)
            cv = _custom_values(row, idx)
            if cv:
                c.custom = {**(c.custom or {}), **cv}
            if is_new:
                db.add(c)
                cache[name.lower()] = c
                res.created += 1
            else:
                res.updated += 1
        except (RowError, ValueError) as e:
            res.errors.append((n, row, str(e)))
        if n % BATCH == 0:
            db.flush()
            if progress:
                progress(n, res)
    db.flush()
    return res


def _process_invoices(db, imp, idx, rows, progress) -> Result:
    res, now = Result(), datetime.now(UTC)
    customers = _customer_cache(db, imp.org_id)
    invoices = {i.number: i for i in db.scalars(select(Invoice).where(Invoice.org_id == imp.org_id))}
    seen_numbers: set[str] = set()
    for n, row in enumerate(rows, start=1):
        try:
            cname = cell_str(_get(row, idx, "customer_name"))
            number = cell_str(_get(row, idx, "invoice_number"))
            if not cname:
                raise RowError("customer name is empty")
            if not number:
                raise RowError("invoice number is empty")
            if number in seen_numbers:
                raise RowError(f"invoice {number} appears twice in this file")
            src_status = parse_status(_get(row, idx, "status")) if "status" in idx else None
            if src_status == "skip":  # Zoho drafts / cancelled are not receivables
                res.skipped += 1
                seen_numbers.add(number)
                continue
            issue = parse_date(_get(row, idx, "issue_date"))
            if "due_date" in idx and not is_blank(_get(row, idx, "due_date")):
                due = parse_date(_get(row, idx, "due_date"))
            elif "credit_days" in idx and not is_blank(_get(row, idx, "credit_days")):
                days = cell_str(_get(row, idx, "credit_days")).lower().replace("days", "").strip()
                if not days.isdigit():
                    raise RowError(f"credit days must be a number: {days!r}")
                due = issue + timedelta(days=int(days))
            else:
                raise RowError("due date is empty (map a due date or credit days column)")
            if due < issue:
                raise RowError("due date is before invoice date")

            has_amt = "amount" in idx and not is_blank(_get(row, idx, "amount"))
            has_out = "outstanding" in idx and not is_blank(_get(row, idx, "outstanding"))
            if not (has_amt or has_out):
                raise RowError("amount is empty")
            amount = abs(parse_amount(_get(row, idx, "amount"))) if has_amt else None
            outstanding_amt = abs(parse_amount(_get(row, idx, "outstanding"))) if has_out else None
            if amount is None:
                amount, paid = outstanding_amt, 0
            elif outstanding_amt is not None:
                if outstanding_amt > amount:
                    raise RowError("outstanding is more than the invoice amount")
                paid = amount - outstanding_amt
            elif "amount_paid" in idx and not is_blank(_get(row, idx, "amount_paid")):
                paid = abs(parse_amount(_get(row, idx, "amount_paid")))
            else:
                paid = 0
            if src_status == "paid" and not has_out and "amount_paid" not in idx:
                paid = amount
            if amount == 0:
                raise RowError("amount is zero")
            link = cell_str(_get(row, idx, "payment_link")) if "payment_link" in idx else None
            if link and not link.startswith(("https://", "http://")):
                raise RowError(f"payment link must start with https:// ({link[:40]!r})")
            cv = _custom_values(row, idx)
            ccv = _custom_values(row, idx, "__customer_custom__")
            if "phone" in idx:
                parse_phone(_get(row, idx, "phone"))  # validate on every row, not only for new customers

            cust = customers.get(cname.lower())
            if cust is None:
                cust = Customer(org_id=imp.org_id, name=cname[:300], source=imp.source)
                _apply_customer_fields(cust, row, idx, imp.source, now)
                db.add(cust)
                db.flush()
                customers[cname.lower()] = cust
            elif "phone" in idx and not cust.phone_e164:
                _apply_customer_fields(cust, row, idx, imp.source, now)
            if ccv and any((cust.custom or {}).get(k) != v for k, v in ccv.items()):
                cust.custom = {**(cust.custom or {}), **ccv}

            inv = invoices.get(number)
            if inv is None:
                inv = Invoice(org_id=imp.org_id, customer_id=cust.id, number=number[:100], issue_date=issue,
                              due_date=due, amount_paise=amount, amount_paid_paise=min(paid, amount),
                              status=status_for(amount, paid), source=imp.source, custom=cv,
                              payment_link_url=link)
                if src_status == "written_off":
                    inv.status = "written_off"
                db.add(inv)
                invoices[number] = inv
                res.created += 1
            else:
                before = {"amount_paise": inv.amount_paise, "amount_paid_paise": inv.amount_paid_paise,
                          "status": inv.status, "due_date": str(inv.due_date)}
                old_paid = inv.amount_paid_paise
                inv.customer_id, inv.issue_date, inv.due_date, inv.amount_paise = cust.id, issue, due, amount
                # never lower a payment we already recorded (e.g. entered manually)
                inv.amount_paid_paise = min(max(inv.amount_paid_paise, paid), amount)
                inv.status = status_for(amount, inv.amount_paid_paise, inv.status)
                if src_status == "written_off":
                    inv.status = "written_off"
                if link:
                    inv.payment_link_url = link
                if cv:
                    inv.custom = {**(inv.custom or {}), **cv}
                if inv.amount_paid_paise > old_paid:
                    # the tracker shows more paid than last time: record it so "collected" reports see it
                    db.add(Payment(org_id=imp.org_id, invoice_id=inv.id, customer_id=cust.id,
                                   amount_paise=inv.amount_paid_paise - old_paid, paid_at=now,
                                   source=imp.source, external_ref=f"import:{imp.id}:{number}"[:100]))
                    res.payments += 1
                after = {"amount_paise": inv.amount_paise, "amount_paid_paise": inv.amount_paid_paise,
                         "status": inv.status, "due_date": str(inv.due_date)}
                if before != after:
                    audit(db, org_id=imp.org_id, user_id=imp.created_by, action="import_update",
                          entity="invoice", entity_id=inv.id, before=before, after=after)
                res.updated += 1
            seen_numbers.add(number)
        except (RowError, ValueError) as e:
            res.errors.append((n, row, str(e)))
        if n % BATCH == 0:
            db.flush()
            if progress:
                progress(n, res)
    db.flush()
    return res


def _csv_safe(v):
    """Excel runs cells starting with = + - @ as formulas; a tab/CR start can smuggle one too."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def error_report_csv(columns: list[str], errors: list[tuple[int, list, str]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["row", "error", *[_csv_safe(c) for c in columns]])
    for n, raw, msg in errors:
        w.writerow([n, _csv_safe(msg), *[_csv_safe(display(c)) for c in raw]])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel opens UTF-8 correctly


def run_import(db: Session, imp: Import) -> None:
    """Executed by the Celery task inside the org's tenant session."""
    storage.assert_org_path(imp.org_id, imp.storage_path)
    imp.status = "running"
    db.commit()
    try:
        columns, rows = read_table(storage.read_bytes(imp.storage_path), imp.filename, imp.kind,
                                   (imp.meta or {}).get("sheet"))
        imp.total_rows = len(rows)

        def progress(n, r):
            imp.processed_rows, imp.error_rows = n, len(r.errors)
            db.commit()

        res = process(db, imp, columns, rows, progress)
        if res.errors:
            path = storage.org_path(imp.org_id, "imports", str(imp.id), "errors.csv")
            storage.write_bytes(path, error_report_csv(columns, res.errors))
            imp.error_report_path = path
            imp.meta = {**(imp.meta or {}), "first_errors": [
                {"row": n, "error": m} for n, _, m in res.errors[:20]]}
        imp.processed_rows, imp.error_rows = len(rows), len(res.errors)
        imp.created_rows, imp.updated_rows = res.created, res.updated
        imp.meta = {**(imp.meta or {}), "skipped": res.skipped, "payments": res.payments}
        imp.status, imp.finished_at = "done", datetime.now(UTC)
        audit(db, org_id=imp.org_id, user_id=imp.created_by, action="import", entity="import",
              entity_id=imp.id, after={"kind": imp.kind, "created": res.created, "updated": res.updated,
                                       "skipped": res.skipped, "payments": res.payments,
                                       "errors": len(res.errors), "rows": len(rows)})
        db.commit()
    except Exception as e:
        db.rollback()
        imp = db.get(Import, imp.id)
        imp.status, imp.error_message, imp.finished_at = "failed", str(e)[:1000], datetime.now(UTC)
        db.commit()
        if not isinstance(e, ValueError):
            raise
