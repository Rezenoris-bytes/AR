from datetime import date
from decimal import Decimal

import pytest

from app.services.parsing import parse_amount, parse_bool, parse_date, suggest_mapping


@pytest.mark.parametrize("raw,expected", [
    ("05/11/2026", date(2026, 11, 5)), ("05-11-2026", date(2026, 11, 5)), ("5.11.2026", date(2026, 11, 5)),
    ("2026-11-05", date(2026, 11, 5)), ("05-Nov-2026", date(2026, 11, 5)), ("5-Nov-26", date(2026, 11, 5)),
    ("5 November 2026", date(2026, 11, 5)), ("2026-11-05 00:00:00", date(2026, 11, 5)),
    (46331, date(2026, 11, 5)), ("46331", date(2026, 11, 5)),
])
def test_dates_day_first(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["31/31/2026", "13/13/13", "tomorrow", "", None, 12])
def test_bad_dates(raw):
    with pytest.raises(ValueError):
        parse_date(raw)


@pytest.mark.parametrize("raw,paise", [
    (1180.0, 118000), (1179.66, 117966), (0.1, 10), (123456.78, 12345678), (500, 50000),
    ("1,18,000.00", 11800000), ("₹ 1,180", 118000), ("1,180.00 Dr", 118000), ("(250.50)", -25050),
    (Decimal("1180.5"), 118050), (Decimal("1180.50"), 118050),
])
def test_amounts_exact(raw, paise):
    assert parse_amount(raw) == paise


def test_float_noise_never_leaks():
    # 0.1 + 0.2 in binary is 0.30000000000000004; a spreadsheet cell holding 0.3 is read as repr 0.3
    assert parse_amount(0.3) == 30
    with pytest.raises(ValueError):
        parse_amount(0.1 + 0.2)  # a real >2-decimal value is rejected, never silently rounded


def test_bool():
    assert parse_bool("Yes") and parse_bool("haan") and not parse_bool("no") and not parse_bool(None)


def test_suggest_mapping_tally_bills_receivable():
    cols = ["Date", "Ref. No.", "Party's Name", "Mobile No", "Pending Amount", "Due on"]
    m = suggest_mapping("invoices", cols)
    assert m["issue_date"] == "Date" and m["invoice_number"] == "Ref. No."
    assert m["customer_name"] == "Party's Name" and m["phone"] == "Mobile No"
    assert m["outstanding"] == "Pending Amount" and m["due_date"] == "Due on"


def test_suggest_mapping_zoho_export():
    cols = ["Invoice Date", "Invoice Number", "Customer Name", "Due Date", "Total", "Balance"]
    m = suggest_mapping("invoices", cols)
    assert (m["issue_date"], m["invoice_number"], m["customer_name"], m["due_date"], m["amount"], m["outstanding"]) \
        == ("Invoice Date", "Invoice Number", "Customer Name", "Due Date", "Total", "Balance")
