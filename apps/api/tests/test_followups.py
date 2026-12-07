"""Follow-up tasks: create, assign, Overdue/Today/Upcoming, complete (adds a remark), permissions, isolation."""
from datetime import date, timedelta

import pytest

from tests.conftest import auth, make_org


@pytest.fixture
def shop(client):
    org_id, h = make_org(client, "boss@fu.in", "FU Shop")
    c = client.post("/customers", json={"name": "Sharma Traders", "phone_e164": "9876543210"}, headers=h).json()
    inv = client.post("/invoices", json={"customer_id": c["id"], "number": "INV-9", "issue_date": "2026-11-01",
                                         "due_date": "2026-11-30", "amount_paise": 50000}, headers=h).json()
    return org_id, h, c, inv


def add_member(client, org_id, h, email, role):
    r = client.post("/org/invites", json={"email": email, "role": role}, headers=h)
    token = r.json()["link"].split("token=")[1]
    u = auth(email)
    assert client.post("/invites/accept", json={"token": token}, headers=u).status_code == 200
    uid = client.get("/me", headers=u).json()["id"]
    return uid, auth(email, org_id)


def fu(client, h, **kw):
    r = client.post("/follow-ups", json=kw, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_buckets_mine_and_summary(client, shop, monkeypatch):
    org_id, h, c, inv = shop
    today = date(2026, 12, 7)
    monkeypatch.setattr("app.routers.followups.org_today", lambda db, org: today)
    ravi_id, rh = add_member(client, org_id, h, "ravi@fu.in", "member")

    a = fu(client, h, customer_id=c["id"], title="Call accountant", due_date=str(today - timedelta(days=2)))
    b = fu(client, h, invoice_id=inv["id"], title="Collect cheque", due_date=str(today))
    fu(client, h, customer_id=c["id"], title="Ravi visits", due_date=str(today + timedelta(days=3)),
       assigned_to=ravi_id)
    assert a["bucket"] == "overdue" and b["bucket"] == "today"
    assert b["customer_id"] == c["id"] and b["invoice_number"] == "INV-9"   # customer taken from the invoice
    assert a["assignee_email"] == "boss@fu.in"                              # defaults to the creator

    mine = client.get("/follow-ups", headers=h).json()
    assert [x["title"] for x in mine] == ["Call accountant", "Collect cheque"]      # sorted by date
    everyone = client.get("/follow-ups", params={"scope": "all"}, headers=h).json()
    assert [x["bucket"] for x in everyone] == ["overdue", "today", "upcoming"]
    assert [x["title"] for x in client.get("/follow-ups", headers=rh).json()] == ["Ravi visits"]
    assert len(client.get("/follow-ups", params={"customer_id": c["id"]}, headers=rh).json()) == 3

    s = client.get("/follow-ups/summary", headers=h).json()
    assert (s["overdue"], s["due_today"], s["upcoming"], s["mine_overdue"], s["mine_due_today"]) == (1, 1, 1, 1, 1)
    assert client.get("/follow-ups/summary", headers=rh).json()["mine_overdue"] == 0


def test_complete_adds_remark_and_reopen(client, shop):
    _, h, c, _ = shop
    f = fu(client, h, customer_id=c["id"], title="Call accountant", due_date="2026-12-07")
    r = client.patch(f"/follow-ups/{f['id']}", json={"done": True, "done_note": "Cheque on 15th"}, headers=h)
    assert r.status_code == 200 and r.json()["bucket"] == "done" and r.json()["done_note"] == "Cheque on 15th"
    assert client.get("/follow-ups", headers=h).json() == []
    assert len(client.get("/follow-ups", params={"status": "done"}, headers=h).json()) == 1
    notes = client.get("/notes", params={"customer_id": c["id"]}, headers=h).json()
    assert notes[0]["body"] == "Follow-up done: Call accountant — Cheque on 15th"
    r = client.patch(f"/follow-ups/{f['id']}", json={"done": False}, headers=h)
    assert r.json()["done_at"] is None and r.json()["bucket"] != "done"


def test_edit_reassign_delete(client, shop):
    org_id, h, c, _ = shop
    anita_id, _ = add_member(client, org_id, h, "anita@fu.in", "member")
    f = fu(client, h, customer_id=c["id"], title="Call", due_date="2026-12-07")
    r = client.patch(f"/follow-ups/{f['id']}", json={"title": "Call again", "due_date": "2026-12-09",
                                                      "assigned_to": anita_id}, headers=h).json()
    assert (r["title"], r["due_date"], r["assignee_email"]) == ("Call again", "2026-12-09", "anita@fu.in")
    assert client.delete(f"/follow-ups/{f['id']}", headers=h).status_code == 204
    assert client.get("/follow-ups", params={"scope": "all"}, headers=h).json() == []


def test_validation_and_permissions(client, shop):
    org_id, h, c, _ = shop
    outsider_org, oh = make_org(client, "out@x.in", "Other")
    out_id = client.get("/me", headers=oh).json()["id"]
    bad = client.post("/follow-ups", json={"customer_id": c["id"], "title": "x", "due_date": "2026-12-07",
                                           "assigned_to": out_id}, headers=h)
    assert bad.status_code == 422                                                  # not in my team
    assert client.post("/follow-ups", json={"title": "x", "due_date": "2026-12-07"}, headers=h).status_code == 422
    assert client.post("/follow-ups", json={"customer_id": c["id"], "title": "  ", "due_date": "2026-12-07"},
                       headers=h).status_code == 422
    _, vh = add_member(client, org_id, h, "viewer@fu.in", "viewer")
    assert client.post("/follow-ups", json={"customer_id": c["id"], "title": "x", "due_date": "2026-12-07"},
                       headers=vh).status_code == 403
    assert client.get("/follow-ups", headers=vh).status_code == 200


def test_other_org_cannot_see_or_touch(client, shop):
    _, h, c, _ = shop
    f = fu(client, h, customer_id=c["id"], title="Secret", due_date="2026-12-07")
    _, oh = make_org(client, "spy@x.in", "Spy")
    assert client.get("/follow-ups", params={"scope": "all"}, headers=oh).json() == []
    assert client.patch(f"/follow-ups/{f['id']}", json={"done": True}, headers=oh).status_code == 404
    assert client.delete(f"/follow-ups/{f['id']}", headers=oh).status_code == 404
    # can't attach a task to another org's customer
    assert client.post("/follow-ups", json={"customer_id": c["id"], "title": "x", "due_date": "2026-12-07"},
                       headers=oh).status_code == 422
