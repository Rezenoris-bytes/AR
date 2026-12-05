"""Tags fields, filtering invoices by customer fields (region), breakdown by any field, tracker import."""
import io

import openpyxl

from tests.conftest import make_org
from tests.test_customisation import _customer, _invoice


def _setup(client, email="reg@example.com"):
    _, h = make_org(client, email, "Region Co")
    r = client.post("/custom-fields", headers=h, json={"entity": "customer", "label": "Region", "type": "select",
                                                       "options": ["North", "South", "East", "West"]})
    assert r.status_code == 201, r.text
    r = client.post("/custom-fields", headers=h, json={"entity": "customer", "label": "Tags", "type": "tags"})
    assert r.status_code == 201, r.text
    return h


def test_tags_are_cleaned_deduped_and_validated(client):
    h = _setup(client)
    c = client.post("/customers", headers=h, json={"name": "A", "custom": {"tags": "Key account, slow payer; key ACCOUNT"}})
    assert c.status_code == 201, c.text
    assert c.json()["custom"]["tags"] == ["Key account", "slow payer"]
    c2 = client.patch(f"/customers/{c.json()['id']}", headers=h, json={"custom": {"tags": ["VIP"]}}).json()
    assert c2["custom"]["tags"] == ["VIP"]
    cleared = client.patch(f"/customers/{c.json()['id']}", headers=h, json={"custom": {"tags": []}}).json()
    assert "tags" not in cleared["custom"]
    too_many = client.post("/customers", headers=h, json={"name": "B", "custom": {"tags": [f"t{i}" for i in range(21)]}})
    assert too_many.status_code == 422
    # a list is not accepted for a single-value field
    assert client.post("/customers", headers=h, json={"name": "C", "custom": {"region": ["North"]}}).status_code == 422


def test_tags_with_fixed_options(client):
    _, h = make_org(client, "tagopt@example.com", "Tag Opt")
    client.post("/custom-fields", headers=h, json={"entity": "invoice", "label": "Labels", "type": "tags",
                                                   "options": ["Urgent", "Legal"]})
    c = _customer(client, h)
    ok = _invoice(client, h, c, "L-1", custom={"labels": "urgent"})
    assert ok["custom"]["labels"] == ["Urgent"]
    bad = client.post("/invoices", headers=h, json={"customer_id": c["id"], "number": "L-2", "issue_date": "2026-01-01",
                                                    "due_date": "2026-02-01", "amount_paise": 100,
                                                    "custom": {"labels": "Other"}})
    assert bad.status_code == 422


def test_filter_invoices_by_customer_region_and_tag_and_save_view(client):
    h = _setup(client, "reg2@example.com")
    s = client.post("/customers", headers=h, json={"name": "South Co", "custom": {"region": "South",
                                                                                    "tags": ["Key account"]}}).json()
    n = client.post("/customers", headers=h, json={"name": "North Co", "custom": {"region": "North"}}).json()
    _invoice(client, h, s, "S-1")
    _invoice(client, h, s, "S-2")
    _invoice(client, h, n, "N-1")

    south = client.get("/invoices", headers=h, params={"ccf": "region:south"}).json()
    assert south["total"] == 2 and south["items"][0]["customer_custom"]["region"] == "South"
    tagged = client.get("/invoices", headers=h, params={"ccf": "tags:KEY ACCOUNT"}).json()
    assert {i["number"] for i in tagged["items"]} == {"S-1", "S-2"}
    unset = client.get("/invoices", headers=h, params={"ccf": "tags:"}).json()
    assert {i["number"] for i in unset["items"]} == {"N-1"}

    v = client.post("/saved-views", headers=h, json={"name": "South", "filters": {"customer_custom": {"region": "South"}}})
    assert v.status_code == 201, v.text
    assert client.get("/invoices", headers=h, params={"view_id": v.json()["id"]}).json()["total"] == 2
    # customers list filters on tags too
    assert [c["name"] for c in client.get("/customers", headers=h, params={"cf": "tags:key account"}).json()["items"]] \
        == ["South Co"]


def test_breakdown_by_region_reconciles(client):
    h = _setup(client, "reg3@example.com")
    s = client.post("/customers", headers=h, json={"name": "S", "custom": {"region": "South", "tags": ["A", "B"]}}).json()
    n = client.post("/customers", headers=h, json={"name": "N", "custom": {"region": "North"}}).json()
    x = client.post("/customers", headers=h, json={"name": "X"}).json()
    _invoice(client, h, s, "S-1", amount=10_000, due="2026-01-01")
    _invoice(client, h, s, "S-2", amount=5_005, due="2999-01-01")
    _invoice(client, h, n, "N-1", amount=7_000, due="2026-01-01")
    _invoice(client, h, x, "X-1", amount=1_001, due="2026-01-01")
    paid = _invoice(client, h, n, "N-2", amount=999)
    client.post(f"/invoices/{paid['id']}/payments", headers=h, json={"amount_paise": 999})

    b = client.get("/dashboard/breakdown", headers=h, params={"field": "region"}).json()
    rows = {r["value"]: r for r in b["rows"]}
    assert rows["South"]["outstanding_paise"] == 15_005 and rows["South"]["overdue_paise"] == 10_000
    assert rows["South"]["invoices"] == 2 and rows["South"]["customers"] == 1
    assert rows["North"]["outstanding_paise"] == 7_000 and rows[None]["outstanding_paise"] == 1_001
    assert b["rows"][-1]["value"] is None and not b["multi_valued"]
    dash = client.get("/dashboard", headers=h).json()
    assert sum(r["outstanding_paise"] for r in b["rows"]) == b["total_outstanding_paise"] \
        == dash["cards"]["outstanding_paise"]

    t = client.get("/dashboard/breakdown", headers=h, params={"field": "tags"}).json()
    assert t["multi_valued"] and {r["value"] for r in t["rows"]} == {"A", "B", None}
    assert client.get("/dashboard/breakdown", headers=h, params={"field": "nope"}).status_code == 404


def test_breakdown_is_tenant_scoped(client):
    h = _setup(client, "reg4@example.com")
    s = client.post("/customers", headers=h, json={"name": "S", "custom": {"region": "South"}}).json()
    _invoice(client, h, s, "S-1", amount=500)
    other = _setup(client, "reg5@example.com")
    b = client.get("/dashboard/breakdown", headers=other, params={"field": "region"}).json()
    assert b["rows"] == [] and b["total_outstanding_paise"] == 0


def test_invoice_tracker_import_fills_customer_region_and_tags(client):
    h = _setup(client, "reg6@example.com")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Invoice Number", "Customer Name", "Invoice Date", "Due Date", "Total", "Region", "Tags"])
    ws.append(["T-1", "Kumar Agencies", "01/10/2026", "31/10/2026", 1180, "south", "Key account, Slow payer"])
    ws.append(["T-2", "Kumar Agencies", "02/10/2026", "01/11/2026", 590, "", ""])
    ws.append(["T-3", "Raj Stores", "03/10/2026", "02/11/2026", 100, "Central", ""])
    buf = io.BytesIO()
    wb.save(buf)
    imp = client.post("/imports", headers=h, data={"kind": "invoices"}, files={"file": ("t.xlsx", buf.getvalue())}).json()
    m = imp["suggested_mapping"]
    assert m["customer:region"] == "Region" and m["customer:tags"] == "Tags"
    assert imp["field_labels"]["customer:region"].startswith("Customer: Region")
    done = client.post(f"/imports/{imp['id']}/start", headers=h, json={"mapping": m}).json()
    assert done["status"] == "done" and done["created_rows"] == 2 and done["error_rows"] == 1  # "Central" not an option
    kumar = client.get("/customers", headers=h, params={"q": "Kumar"}).json()["items"][0]
    assert kumar["custom"] == {"region": "South", "tags": ["Key account", "Slow payer"]}  # blank row didn't erase
