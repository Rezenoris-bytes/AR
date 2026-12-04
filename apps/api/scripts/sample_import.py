"""Generate a realistic invoices file (Tally 'Bills Receivable' style) with deliberate bad rows.

    uv run python scripts/sample_import.py 5000 sample-invoices.xlsx
"""
import io
import random
import sys
from datetime import date, timedelta

from openpyxl import Workbook

PARTIES = ["Sharma Traders", "Gupta & Sons", "Mehta Agencies", "Patel Distributors", "Iyer Enterprises",
           "Khan Wholesale", "Reddy Steels", "Singh Hardware", "Das Pharma", "Joshi Textiles",
           "Agarwal Foods", "Nair Electricals", "Bose Paper Mart", "Kulkarni Auto Parts", "Verma Plastics"]
BAD = ("bad_date", "no_amount", "bad_phone", "due_before_issue", "dup_number", "no_party", "bad_amount")


def build(rows: int = 5000, bad_every: int = 50, seed: int = 7) -> tuple[bytes, int]:
    rnd = random.Random(seed)  # noqa: S311 - sample data, not crypto
    wb = Workbook()
    ws = wb.active
    ws.append(["Sharma Distributors Pvt Ltd"])           # Tally-style title rows above the header
    ws.append(["Bills Receivable", None, None, "1-Apr-2026 to 30-Nov-2026"])
    ws.append([])
    ws.append(["Date", "Ref. No.", "Party's Name", "Mobile No", "Pending Amount", "Due on"])
    bad_count = 0
    for i in range(1, rows + 1):
        issue = date(2026, 4, 1) + timedelta(days=rnd.randint(0, 240))
        due = issue + timedelta(days=rnd.choice((15, 30, 45, 60)))
        party = PARTIES[i % len(PARTIES)] + ("" if i % 3 else f" {i % 97}")
        phone = f"9{rnd.randint(100000000, 999999999)}"
        amt = round(rnd.uniform(500, 250000), 2)
        row = [issue.strftime("%d-%m-%Y"), f"SD/{i:05d}", party, phone, amt, due]
        if i % bad_every == 0:
            kind = BAD[(i // bad_every) % len(BAD)]
            bad_count += 1
            if kind == "bad_date":
                row[0] = "31/31/2026"
            elif kind == "no_amount":
                row[4] = None
            elif kind == "bad_phone":
                row[3] = "12345"
            elif kind == "due_before_issue":
                row[5] = issue - timedelta(days=5)
            elif kind == "dup_number":
                row[1] = "SD/00001"
            elif kind == "no_party":
                row[2] = None
            elif kind == "bad_amount":
                row[4] = "12.345.6"
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), bad_count


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    out = sys.argv[2] if len(sys.argv) > 2 else "sample-invoices.xlsx"
    data, bad = build(n)
    with open(out, "wb") as f:
        f.write(data)
    print(f"wrote {out}: {n} rows, {bad} deliberately bad")
