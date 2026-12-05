"""Settings, reminder rules, templates, custom fields, saved views, notes, and their tenant isolation."""
import io

import openpyxl

from tests.conftest import auth, make_org
from tests.test_auth_roles import _add_member


def _customer(client, h, name="Sharma Traders"):
    return client.post("/customers", json={"name": name}, headers=h).json()


def _invoice(client, h, cust, number, due="2026-11-01", amount=100000, **extra):
    r = client.post("/invoices", headers=h, json={"customer_id": cust["id"], "number": number,
                                                  "issue_date": "2025-12-01", "due_date": due,
                                                  "amount_paise": amount, **extra})
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- settings
def test_new_org_gets_editable_defaults(client):
    _, h = make_org(client, "set@example.com", "Settings Co")
    s = client.get("/settings", headers=h).json()
    assert s["send_window_start"] == "10:00:00" and s["send_window_end"] == "19:00:00"
    assert s["reminders_mode"] == "dry_run" and s["aging_buckets"] == [30, 60, 90]
    rules = client.get("/reminder-rules", headers=h).json()
    assert [r["offset_days"] for r in rules] == [-3, 0, 3, 7, 15, 30]
    tpls = client.get("/message-templates", headers=h).json()
    assert {(t["name"], t["language"]) for t in tpls} >= {("payment_reminder_due", "en"),
                                                          ("payment_reminder_due", "hi")}


def test_update_settings_validates(client):
    _, h = make_org(client, "set2@example.com", "Settings Two")
    ok = client.patch("/settings", headers=h, json={
        "send_window_start": "09:30", "send_window_end": "18:00", "skip_sundays": False,
        "aging_buckets": [15, 45, 90, 180], "reminders_mode": "off", "business_display_name": "S2 Pvt Ltd"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["aging_buckets"] == [15, 45, 90, 180] and ok.json()["skip_sundays"] is False
    assert client.patch("/settings", headers=h, json={"send_window_start": "20:00"}).status_code == 422
    assert client.patch("/settings", headers=h, json={"aging_buckets": [60, 30]}).status_code == 422
    assert client.patch("/settings", headers=h, json={"timezone": "Mars/Base"}).status_code == 422
    assert client.patch("/settings", headers=h, json={"reminders_mode": "spam"}).status_code == 422


def test_only_admins_change_settings(client):
    org, h = make_org(client, "own@example.com", "Roles Co")
    _add_member(client, org, "mem@example.com", "member")
    mh = auth("mem@example.com", org)
    assert client.get("/settings", headers=mh).status_code == 200
    assert client.patch("/settings", headers=mh, json={"skip_sundays": False}).status_code == 403
    assert client.post("/custom-fields", headers=mh, json={"entity": "invoice", "label": "X"}).status_code == 403
    assert client.post("/reminder-rules", headers=mh,
                       json={"offset_days": 1, "template_name": "payment_reminder_due"}).status_code == 403


# ---------------------------------------------------------------- rules & templates
def test_rule_crud_and_template_check(client):
    _, h = make_org(client, "rule@example.com", "Rule Co")
    assert client.post("/reminder-rules", headers=h,
                       json={"offset_days": 45, "template_name": "nope"}).status_code == 422
    r = client.post("/reminder-rules", headers=h,
                    json={"offset_days": 45, "template_name": "payment_reminder_overdue_final"})
    assert r.status_code == 201
    rid = r.json()["id"]
    assert client.patch(f"/reminder-rules/{rid}", headers=h, json={"active": False}).json()["active"] is False
    assert client.delete(f"/reminder-rules/{rid}", headers=h).status_code == 204


def test_template_validation_preview_and_param_order(client):
    _, h = make_org(client, "tpl@example.com", "Tpl Co")
    bad = client.post("/message-templates", headers=h, json={"name": "x", "language": "en",
                                                            "body": "Hi {{customer}}"})
    assert bad.status_code == 422 and "customer" in bad.json()["detail"]
    r = client.post("/message-templates", headers=h, json={
        "name": "tamil_reminder", "language": "ta",
        "body": "வணக்கம் {{customer_name}}, {{invoice_number}} - {{amount}}\nLink: {{payment_link}}"})
    assert r.status_code == 201, r.text
    assert r.json()["param_order"] == ["customer_name", "invoice_number", "amount", "payment_link"]
    p = client.post("/message-templates/preview", headers=h,
                    json={"body": "Dear {{customer_name}}, pay {{amount}} to {{business_name}}"}).json()
    assert p["text"] == "Dear Sharma Traders, pay ₹1,00,000.00 to Tpl Co" and p["unknown_variables"] == []


def test_cannot_delete_template_used_by_rule(client):
    _, h = make_org(client, "tpl2@example.com", "Tpl Two")
    tpls = [t for t in client.get("/message-templates", headers=h).json() if t["name"] == "payment_reminder_due"]
    assert client.delete(f"/message-templates/{tpls[0]['id']}", headers=h).status_code == 204  # hi copy remains
    assert client.delete(f"/message-templates/{tpls[1]['id']}", headers=h).status_code == 409


# ---------------------------------------------------------------- custom fields
def test_custom_fields_validate_and_filter(client):
    _, h = make_org(client, "cf@example.com", "CF Co")
    br = client.post("/custom-fields", headers=h, json={"entity": "invoice", "label": "Branch", "type": "select",
                                                         "options": ["Chennai", "Whole", "chennai"]}).json()
    assert br["key"] == "branch" and br["options"] == ["Chennai", "Whole"]
    client.post("/custom-fields", headers=h, json={"entity": "invoice", "label": "PO Value", "type": "number"})
    client.post("/custom-fields", headers=h, json={"entity": "invoice", "label": "Follow up", "type": "date"})
    assert client.post("/custom-fields", headers=h,
                       json={"entity": "invoice", "label": "Branch"}).status_code == 409
    c = _customer(client, h)
    a = _invoice(client, h, c, "A-1", custom={"branch": "chennai", "po_value": "1,250.50",
                                              "follow_up": "05/12/2026"})
    assert a["custom"] == {"branch": "Chennai", "po_value": "1250.5", "follow_up": "2026-12-05"}
    _invoice(client, h, c, "A-2", custom={"branch": "Whole"})
    _invoice(client, h, c, "A-3")
    bad = client.post("/invoices", headers=h, json={"customer_id": c["id"], "number": "A-4",
                                                    "issue_date": "2026-10-01", "due_date": "2026-11-01",
                                                    "amount_paise": 1, "custom": {"branch": "Delhi"}})
    assert bad.status_code == 422
    assert client.patch(f"/invoices/{a['id']}", headers=h, json={"custom": {"nope": "x"}}).status_code == 422

    nums = lambda params: sorted(i["number"] for i in client.get("/invoices", headers=h, params=params).json()["items"])  # noqa: E731
    assert nums({"cf": "branch:chennai"}) == ["A-1"]
    assert nums({"cf": "branch:"}) == ["A-3"]
    cleared = client.patch(f"/invoices/{a['id']}", headers=h, json={"custom": {"po_value": None}}).json()
    assert "po_value" not in cleared["custom"] and cleared["custom"]["branch"] == "Chennai"


def test_saved_views_apply_server_side(client):
    org, h = make_org(client, "view@example.com", "View Co")
    client.post("/custom-fields", headers=h, json={"entity": "invoice", "label": "Branch"})
    c = _customer(client, h)
    _invoice(client, h, c, "V-1", due="2026-01-01", custom={"branch": "Chennai"})   # very overdue
    _invoice(client, h, c, "V-2", due="2026-11-20", custom={"branch": "Chennai"})   # ~15 days
    _invoice(client, h, c, "V-3", due="2026-01-01", custom={"branch": "Whole"})
    assert client.post("/saved-views", headers=h, json={"name": "X", "filters": {"custom": {"zone": "1"}}}
                       ).status_code == 422
    v = client.post("/saved-views", headers=h, json={
        "name": "CHENNAI 90+", "filters": {"custom": {"branch": "Chennai"}, "min_days_overdue": 90}}).json()
    got = client.get("/invoices", headers=h, params={"view_id": v["id"]}).json()["items"]
    assert [i["number"] for i in got] == ["V-1"] and got[0]["days_overdue"] > 90
    assert client.get("/saved-views", headers=h).json()[0]["name"] == "CHENNAI 90+"
    # another org cannot use this view id
    _, h2 = make_org(client, "view2@example.com", "View Two")
    assert client.get("/invoices", headers=h2, params={"view_id": v["id"]}).status_code == 404


def test_assignee_must_be_member(client):
    org, h = make_org(client, "asg@example.com", "Assign Co")
    _, other_h = make_org(client, "outsider@example.com", "Other")
    outsider = client.get("/me", headers=auth("outsider@example.com")).json()["id"]
    member = _add_member(client, org, "collector@example.com", "member")
    c = _customer(client, h)
    i = _invoice(client, h, c, "S-1")
    assert client.patch(f"/invoices/{i['id']}", headers=h, json={"assigned_to": outsider}).status_code == 422
    ok = client.patch(f"/invoices/{i['id']}", headers=h, json={"assigned_to": str(member)})
    assert ok.status_code == 200 and ok.json()["assigned_to"] == str(member)
    mine = client.get("/invoices", headers=h, params={"assigned_to": str(member)}).json()
    assert mine["total"] == 1


# ---------------------------------------------------------------- notes
def test_notes_history_and_permissions(client):
    org, h = make_org(client, "note@example.com", "Note Co")
    _add_member(client, org, "m1@example.com", "member")
    _add_member(client, org, "m2@example.com", "member")
    c = _customer(client, h)
    i = _invoice(client, h, c, "N-1")
    n = client.post("/notes", headers=auth("m1@example.com", org),
                    json={"invoice_id": i["id"], "body": "Promised by Friday on call"}).json()
    assert n["customer_id"] == c["id"] and n["author_email"] == "m1@example.com"
    assert client.get("/notes", headers=h, params={"customer_id": c["id"]}).json()[0]["body"].startswith("Promised")
    assert client.delete(f"/notes/{n['id']}", headers=auth("m2@example.com", org)).status_code == 403
    assert client.delete(f"/notes/{n['id']}", headers=h).status_code == 204  # owner may

    _, h2 = make_org(client, "note2@example.com", "Other Note")
    assert client.post("/notes", headers=h2, json={"invoice_id": i["id"], "body": "x"}).status_code == 422
    assert client.get("/notes", headers=h2, params={"customer_id": c["id"]}).json() == []


# ---------------------------------------------------------------- imports: tracker workbook
def _tracker() -> bytes:
    wb = openpyxl.Workbook()
    s = wb.active
    s.title = "SUMMARY"
    s.append(["Branch", "Total"])
    s.append(["Chennai", 5000])
    w = wb.create_sheet("WHOLE")
    w.append(["Invoice Date", "Invoice Number", "Customer Name", "Due Date", "Total", "Balance",
              "Invoice Status", "Branch", "Remarks"])
    w.append(["01/10/2026", "Z-1", "Kumar Agencies", "31/10/2026", 1180, 1180, "Overdue", "Chennai", "call"])
    w.append(["02/10/2026", "Z-2", "Kumar Agencies", "01/11/2026", 2360, 0, "Paid", "Whole", ""])
    w.append(["03/10/2026", "Z-3", "Raj Stores", "02/11/2026", 590, 590, "Draft", "Chennai", ""])
    w.append(["04/10/2026", "Z-4", "Raj Stores", "03/11/2026", 999.99, 999.99, "Void", "Delhi", ""])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_tracker_import_picks_sheet_maps_custom_and_status(client):
    _, h = make_org(client, "trk@example.com", "Tracker Co")
    client.post("/custom-fields", headers=h, json={"entity": "invoice", "label": "Branch"})
    client.post("/custom-fields", headers=h, json={"entity": "invoice", "label": "Remarks"})
    imp = client.post("/imports", headers=h, data={"kind": "invoices"},
                      files={"file": ("tracker.xlsx", _tracker())}).json()
    assert imp["sheets"] == ["SUMMARY", "WHOLE"] and imp["sheet"] == "WHOLE"
    m = imp["suggested_mapping"]
    assert m["custom:branch"] == "Branch" and m["custom:remarks"] == "Remarks" and m["status"] == "Invoice Status"
    assert "custom:branch" in imp["fields"]

    # switching sheet re-reads columns
    other = client.post(f"/imports/{imp['id']}/sheet", headers=h, json={"sheet": "SUMMARY"}).json()
    assert other["columns"] == ["Branch", "Total"]
    imp = client.post(f"/imports/{imp['id']}/sheet", headers=h, json={"sheet": "WHOLE"}).json()

    done = client.post(f"/imports/{imp['id']}/start", headers=h, json={"mapping": imp["suggested_mapping"]}).json()
    assert done["status"] == "done", done
    assert done["meta"]["skipped"] == 1 and done["created_rows"] == 3
    inv = {i["number"]: i for i in client.get("/invoices", headers=h).json()["items"]}
    assert "Z-3" not in inv
    assert inv["Z-1"]["custom"] == {"branch": "Chennai", "remarks": "call"}
    assert inv["Z-2"]["status"] == "paid" and inv["Z-4"]["status"] == "written_off"
    assert inv["Z-4"]["amount_paise"] == 99999


def test_reimport_with_lower_balance_records_payment(client, owner_engine):
    from sqlalchemy import text

    org, h = make_org(client, "pay@example.com", "Pay Co")

    def run(balance):
        data = f"Invoice Number,Customer Name,Invoice Date,Due Date,Total,Balance\nP-1,Kiran,01/10/2026,31/10/2026,1000,{balance}\n"
        imp = client.post("/imports", headers=h, data={"kind": "invoices"},
                          files={"file": ("p.csv", data.encode())}).json()
        return client.post(f"/imports/{imp['id']}/start", headers=h,
                           json={"mapping": imp["suggested_mapping"]}).json()

    assert run("1000")["meta"]["payments"] == 0
    assert run("400")["meta"]["payments"] == 1
    assert run("400")["meta"]["payments"] == 0  # idempotent
    with owner_engine.begin() as c:  # FORCE RLS applies to the owner too: set the org context
        c.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org})
        rows = c.execute(text("SELECT amount_paise, source FROM payments")).all()
    assert rows == [(60000, "csv")]
