import csv
import io
import time
import uuid

import pytest
from sqlalchemy import text

from app.worker import MissingOrgId, process_import
from scripts.sample_import import build
from tests.conftest import make_org


def upload(client, h, data: bytes, name: str, kind="invoices"):
    return client.post("/imports", headers=h, data={"kind": kind}, files={"file": (name, data)})


def start(client, h, imp):
    return client.post(f"/imports/{imp['id']}/start", headers=h, json={"mapping": imp["suggested_mapping"]})


def test_5000_row_tally_file_with_row_errors(client):
    org, h = make_org(client, "big@example.com", "Big Distributor")
    data, bad = build(5000, bad_every=50)
    r = upload(client, h, data, "bills-receivable.xlsx")
    assert r.status_code == 201, r.text
    imp = r.json()
    assert imp["status"] == "mapping" and imp["total_rows"] == 5000
    assert imp["columns"][:3] == ["Date", "Ref. No.", "Party's Name"]  # header found below title rows
    assert imp["suggested_mapping"]["outstanding"] == "Pending Amount"

    t0 = time.monotonic()
    done = start(client, h, imp).json()  # eager Celery in tests
    took = time.monotonic() - t0
    assert done["status"] == "done", done
    assert done["error_rows"] == bad == 100
    assert done["created_rows"] == 5000 - bad
    assert took < 60, f"import too slow: {took:.1f}s"

    invs = client.get("/invoices", headers=h, params={"limit": 1}).json()
    assert invs["total"] == 5000 - bad

    rep = client.get(f"/imports/{imp['id']}/errors.csv", headers=h)
    assert rep.status_code == 200
    rows = list(csv.reader(io.StringIO(rep.content.decode("utf-8-sig"))))
    assert rows[0][:3] == ["row", "error", "Date"] and len(rows) == bad + 1
    msgs = " | ".join(r[1] for r in rows[1:])
    for expected in ("unrecognised date", "amount is empty", "invalid Indian mobile", "before invoice date",
                     "appears twice", "customer name is empty", "invalid amount"):
        assert expected in msgs, expected


def test_reimport_is_idempotent_and_never_lowers_payments(client, owner_engine):
    org, h = make_org(client, "re@example.com", "Re Co")
    csv1 = b"Invoice No,Customer,Invoice Date,Due Date,Amount,Paid\nA-1,Kumar Stores,01/11/2026,30/11/2026,1180.00,0\n"
    start(client, h, upload(client, h, csv1, "a.csv").json())
    inv = client.get("/invoices", headers=h).json()["items"][0]
    with owner_engine.begin() as c:  # simulate a Razorpay part-payment recorded by us
        c.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org})  # FORCE RLS: even owner
        n = c.execute(text("UPDATE invoices SET amount_paid_paise = 50000, status='partially_paid' WHERE id=:i"),
                      {"i": inv["id"]}).rowcount
        assert n == 1
    res = start(client, h, upload(client, h, csv1, "a.csv").json()).json()
    assert (res["created_rows"], res["updated_rows"]) == (0, 1)
    inv = client.get(f"/invoices/{inv['id']}", headers=h).json()
    assert inv["amount_paid_paise"] == 50000 and inv["status"] == "partially_paid"
    assert client.get("/customers", headers=h).json()["total"] == 1


def test_amount_plus_outstanding_and_credit_days(client):
    _, h = make_org(client, "cd@example.com", "Credit Days Co")
    data = (b"Bill No,Party Name,Bill Date,Credit Days,Bill Amount,Balance\n"
            b"B-1,Rao & Co,05-Nov-2026,30,\"1,18,000.00\",\"18,000.50\"\n")
    imp = upload(client, h, data, "b.csv").json()
    assert start(client, h, imp).json()["status"] == "done"
    inv = client.get("/invoices", headers=h).json()["items"][0]
    assert inv["due_date"] == "2026-12-05"
    assert (inv["amount_paise"], inv["amount_paid_paise"], inv["outstanding_paise"]) == (11800000, 9999950, 1800050)
    assert inv["status"] == "partially_paid" and inv["customer_name"] == "Rao & Co"


def test_customer_import_with_opt_in(client):
    _, h = make_org(client, "cu@example.com", "Customers Co")
    data = b"Name,Mobile,Email,GSTIN,WhatsApp Consent,Language\nAnand Agencies,98765 43210,a@x.in,27AAAPL1234C1ZV,yes,Hindi\nNo Phone Ltd,,,,no,\n"
    imp = upload(client, h, data, "c.csv", kind="customers").json()
    assert start(client, h, imp).json()["created_rows"] == 2
    cs = {c["name"]: c for c in client.get("/customers", headers=h).json()["items"]}
    a = cs["Anand Agencies"]
    assert a["phone_e164"] == "+919876543210" and a["whatsapp_opt_in"] and a["language"] == "hi"
    assert a["opt_in_source"] == "import:csv" and a["opt_in_at"]
    assert not cs["No Phone Ltd"]["whatsapp_opt_in"]


def test_missing_required_mapping_rejected(client):
    _, h = make_org(client, "mm@example.com", "Mapping Co")
    imp = upload(client, h, b"Foo,Bar\n1,2\n", "x.csv").json()
    r = client.post(f"/imports/{imp['id']}/start", headers=h, json={"mapping": {"customer_name": "Foo"}})
    assert r.status_code == 422 and "invoice_number" in r.text
    r = client.post(f"/imports/{imp['id']}/start", headers=h, json={"mapping": {"customer_name": "Nope"}})
    assert r.status_code == 422


def test_rejects_bad_files(client):
    _, h = make_org(client, "bf@example.com", "Bad Files Co")
    assert upload(client, h, b"MZ\x90\x00", "virus.exe").status_code == 422
    assert upload(client, h, b"\x00\x01garbage", "fake.xlsx").status_code == 422


# ------------------------------------------------------------------ isolation
def test_imports_isolated_between_orgs(client):
    a_org, a = make_org(client, "ia@example.com", "Import A")
    b_org, b = make_org(client, "ib@example.com", "Import B")
    data, _ = build(60, bad_every=50)
    imp = upload(client, a, data, "a.xlsx").json()
    start(client, a, imp)
    assert client.get(f"/imports/{imp['id']}", headers=b).status_code == 404
    assert client.get(f"/imports/{imp['id']}/errors.csv", headers=b).status_code == 404
    assert client.post(f"/imports/{imp['id']}/start", headers=b, json={"mapping": {}}).status_code == 404
    assert client.get("/imports", headers=b).json()["total"] == 0
    assert client.get("/invoices", headers=b).json()["total"] == 0
    assert client.get("/invoices", headers=a).json()["total"] == 59


def test_import_task_cannot_run_another_orgs_import(client):
    a_org, a = make_org(client, "ta@example.com", "Task A")
    b_org, _ = make_org(client, "tb@example.com", "Task B")
    imp = upload(client, a, b"Invoice No,Customer,Invoice Date,Due Date,Amount\nX,Y,01/11/2026,30/11/2026,10\n",
                 "a.csv").json()
    with pytest.raises(LookupError):
        process_import(org_id=b_org, import_id=imp["id"])  # B's context cannot even see A's import row
    with pytest.raises(MissingOrgId):
        process_import(import_id=imp["id"])  # no org_id at all


def test_storage_paths_are_org_namespaced(client):
    from app import storage

    org = uuid.uuid4()
    assert storage.org_path(org, "imports", "x", "source.csv") == f"orgs/{org}/imports/x/source.csv"
    for bad in ("..", "a/b", ""):
        with pytest.raises(ValueError):
            storage.org_path(org, bad)
    with pytest.raises(PermissionError):
        storage.assert_org_path(org, f"orgs/{uuid.uuid4()}/imports/x/errors.csv")


def test_preview_and_report_show_indian_dates():
    from datetime import datetime

    from app.services.imports import error_report_csv, preview
    assert preview([[datetime(2026, 7, 22), 1180.0, "x"]]) == [["22/07/2026", "1180", "x"]]
    assert "22/07/2026" in error_report_csv(["d"], [(1, [datetime(2026, 7, 22)], "bad")]).decode()
