"""Cell parsing for Excel/CSV imports from Indian accounting exports (Tally, Busy, Zoho, Excel).

Dates are always read day-first (dd/mm/yyyy); amounts become exact integer paise.
"""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.money import to_paise
from app.validation import normalize_phone_in

DATE_FORMATS = (
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y",
    "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %B %Y", "%d-%B-%Y", "%b %d, %Y", "%Y/%m/%d",
)
_EXCEL_EPOCH = date(1899, 12, 30)


def is_blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and v != v:  # NaN
        return True
    return isinstance(v, str) and v.strip() in ("", "-", "nan", "NaT", "None")


def cell_str(v) -> str | None:
    if is_blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def parse_date(v) -> date:
    if is_blank(v):
        raise ValueError("date is empty")
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if hasattr(v, "to_pydatetime"):  # pandas Timestamp
        return v.to_pydatetime().date()
    if isinstance(v, int | float) and not isinstance(v, bool):
        if 20000 <= v <= 80000:  # Excel serial day number
            return _EXCEL_EPOCH + timedelta(days=int(v))
        raise ValueError(f"not a date: {v!r}")
    s = str(v).strip()
    s = re.sub(r"\s+00:00:00$", "", s)
    if re.fullmatch(r"\d{5}(\.0)?", s):
        return parse_date(float(s))
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {s!r} (use dd/mm/yyyy)")


def parse_amount(v) -> int:
    """Exact paise from a cell. Excel floats go through repr() (shortest round-trip), never float math."""
    if is_blank(v):
        raise ValueError("amount is empty")
    if isinstance(v, bool):
        raise ValueError("invalid amount")
    if isinstance(v, Decimal):
        v = format(v, "f")
    elif isinstance(v, float):
        v = repr(v)
    elif isinstance(v, int):
        return v * 100
    s = str(v).strip()
    s = re.sub(r"\s*(Dr|Cr|DR|CR)\.?$", "", s)  # Tally "1,180.00 Dr"
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    return to_paise(s)


def parse_bool(v) -> bool:
    if is_blank(v):
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("y", "yes", "true", "1", "haan", "ha", "opt-in", "opted in")


def parse_phone(v) -> str | None:
    return normalize_phone_in(cell_str(v))


# ------------------------------------------------------------------ column mapping
FIELDS = {
    "customers": {
        "name": ("name", "customer", "customer name", "party", "party name", "party's name", "ledger",
                 "ledger name", "contact name", "company name", "display name"),
        "phone": ("phone", "mobile", "mobile no", "mobile number", "phone number", "contact number",
                  "whatsapp", "whatsapp number", "contact no", "ph no"),
        "email": ("email", "email id", "e-mail", "mail", "email address"),
        "gstin": ("gstin", "gst", "gst no", "gstin/uin", "gst number", "gstin no"),
        "language": ("language", "lang", "preferred language"),
        "whatsapp_opt_in": ("whatsapp opt in", "opt in", "whatsapp consent", "consent", "opt-in"),
    },
    "invoices": {
        "customer_name": ("customer", "customer name", "party", "party name", "party's name", "ledger",
                          "ledger name", "name", "buyer", "contact name", "client"),
        "phone": ("phone", "mobile", "mobile no", "mobile number", "phone number", "contact number",
                  "whatsapp", "whatsapp number"),
        "email": ("email", "email id", "e-mail"),
        "invoice_number": ("invoice number", "invoice no", "invoice no.", "invoice #", "invoice", "bill no",
                           "bill number", "ref no", "ref. no.", "voucher no", "vch no", "vch no.", "reference",
                           "number", "inv no"),
        "issue_date": ("invoice date", "date", "bill date", "issue date", "voucher date", "inv date"),
        "due_date": ("due date", "due on", "payment due", "due"),
        "credit_days": ("credit days", "credit period", "payment terms", "terms (days)"),
        "amount": ("amount", "invoice amount", "total", "invoice total", "bill amount", "grand total",
                   "total amount", "opening amount", "net amount", "value"),
        "amount_paid": ("paid", "amount paid", "received", "amount received", "paid amount"),
        "outstanding": ("pending", "pending amount", "balance", "balance due", "outstanding",
                        "outstanding amount", "due amount", "amount due"),
        "whatsapp_opt_in": ("whatsapp opt in", "opt in", "whatsapp consent", "consent"),
        "status": ("invoice status", "inv status", "status"),
        "payment_link": ("payment link", "invoice url", "pay link", "payment url", "link"),
    },
}
LABELS = {
    "name": "Customer name", "customer_name": "Customer name", "phone": "Phone / WhatsApp", "email": "Email",
    "gstin": "GSTIN", "language": "Language", "whatsapp_opt_in": "WhatsApp opt-in",
    "invoice_number": "Invoice number", "issue_date": "Invoice date", "due_date": "Due date",
    "credit_days": "Credit days", "amount": "Invoice amount", "amount_paid": "Amount paid",
    "outstanding": "Outstanding / balance", "status": "Invoice status (Zoho: Draft/Void skipped)",
    "payment_link": "Payment link",
}
CUSTOM_PREFIX = "custom:"
CUSTOMER_PREFIX = "customer:"  # in an invoice import: a column that fills a CUSTOMER custom field (e.g. Region)
REQUIRED = {"customers": ("name",), "invoices": ("customer_name", "invoice_number", "issue_date")}


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9#' ]+", " ", str(h).lower()).strip()


def suggest_mapping(kind: str, columns: list[str], custom: dict[str, str] | None = None,
                    customer_custom: dict[str, str] | None = None) -> dict[str, str | None]:
    """Best guess: exact synonym match first, then 'contains'. Each column used at most once.

    ``custom`` maps custom-field keys to labels; a column whose header equals the label is suggested.
    """
    used: set[str] = set()
    out: dict[str, str | None] = {}
    normed = {c: re.sub(r"\s+", " ", _norm(c)) for c in columns}
    for prefix, labels in ((CUSTOM_PREFIX, custom), (CUSTOMER_PREFIX, customer_custom)):
        for key, label in (labels or {}).items():
            want = re.sub(r"\s+", " ", _norm(label))
            pick = next((c for c in columns if c not in used and normed[c] in (want, key.replace("_", " "))), None)
            if pick:
                out[prefix + key] = pick
                used.add(pick)
    for field, syns in FIELDS[kind].items():
        pick = next((c for c in columns if c not in used and normed[c] in syns), None)
        if pick is None and field not in ("amount", "name", "customer_name"):
            pick = next((c for c in columns if c not in used
                         and any(len(s) > 3 and s in normed[c] for s in syns)), None)
        out[field] = pick
        if pick:
            used.add(pick)
    return out


def header_score(kind: str, row: list) -> int:
    syns = {s for v in FIELDS[kind].values() for s in v}
    return sum(1 for c in row if not is_blank(c) and re.sub(r"\s+", " ", _norm(c)) in syns)


def parse_status(v) -> str | None:
    """Accounting-system invoice status -> 'skip' | 'written_off' | 'paid' | None (derive from amounts)."""
    s = (cell_str(v) or "").strip().lower()
    if s in ("draft", "pending approval", "approved", "cancelled", "canceled"):
        return "skip"
    if s in ("void", "voided", "written off", "write off", "bad debt"):
        return "written_off"
    if s in ("paid", "closed", "settled"):
        return "paid"
    return None
