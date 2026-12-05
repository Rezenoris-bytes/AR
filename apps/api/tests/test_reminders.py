"""Phase 5: reminder schedule, send window, dedupe, opt-in, live sends, delivery webhooks."""
import hashlib
import hmac
import json
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.db import tenant_session
from app.models import Interaction
from app.services import sending
from app.services.reminders import run_for_org
from app.worker import MissingOrgId, run_reminders
from tests.conftest import make_org

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 7, 11, 0, tzinfo=IST)  # Monday 11:00 IST
TODAY = NOW.date()


def _cust(client, h, name, opt_in=True, phone="9876543210", lang="en"):
    r = client.post("/customers", headers=h, json={"name": name, "phone_e164": phone, "whatsapp_opt_in": opt_in,
                                                   "language": lang})
    assert r.status_code == 201, r.text
    return r.json()


def _inv(client, h, cust, number, due: date, amount=118000, **extra):
    r = client.post("/invoices", headers=h, json={"customer_id": cust["id"], "number": number,
                                                  "issue_date": (due - timedelta(days=60)).isoformat(),
                                                  "due_date": due.isoformat(), "amount_paise": amount, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _run(org, now=NOW, **kw):
    with tenant_session(uuid.UUID(org)) as db:
        return run_for_org(db, uuid.UUID(org), now=now, **kw)


def _interactions(org):
    with tenant_session(uuid.UUID(org)) as db:
        return db.scalars(select(Interaction).order_by(Interaction.created_at)).all()


@pytest.fixture
def org(client):
    org, h = make_org(client, "rem@example.com", "Reminder Traders")
    return org, h


def test_schedule_offsets_and_dedupe(client, org):
    org, h = org
    c = _cust(client, h, "Sharma & Sons")
    _inv(client, h, c, "UP-3", TODAY + timedelta(days=3))     # -3 rule
    _inv(client, h, c, "DUE-0", TODAY)                         # 0 rule
    _inv(client, h, c, "OD-7", TODAY - timedelta(days=7))      # +7 rule
    _inv(client, h, c, "OD-5", TODAY - timedelta(days=5))      # +3 rule, 2 days late (catch-up)
    _inv(client, h, c, "OD-20", TODAY - timedelta(days=20))    # nothing within 3-day catch-up
    _inv(client, h, c, "FUT", TODAY + timedelta(days=10))      # nothing yet
    res = _run(org)
    assert res.ran and res.mode == "dry_run"
    got = {i["invoice_number"]: i["offset_days"] for i in res.items}
    assert got == {"UP-3": -3, "DUE-0": 0, "OD-7": 7, "OD-5": 3}
    assert res.dry_run == 4 and not res.queued
    od7 = next(i for i in res.items if i["invoice_number"] == "OD-7")
    assert "7 days overdue" in od7["content"] and "₹1,180.00" in od7["content"]
    assert "Pay here" not in od7["content"]  # no payment link -> line dropped
    again = _run(org, now=NOW + timedelta(hours=2))
    assert again.duplicates == 4 and again.dry_run == 0
    assert len(_interactions(org)) == 4


def test_window_sunday_and_mode(client, org):
    org, h = org
    c = _cust(client, h, "Window Co")
    _inv(client, h, c, "W-1", TODAY)
    assert "send window" in _run(org, now=NOW.replace(hour=20)).reason
    assert "send window" in _run(org, now=NOW.replace(hour=9, minute=59)).reason
    sunday = NOW + timedelta(days=6)
    assert "Sunday" in _run(org, now=sunday).reason
    client.patch("/settings", headers=h, json={"skip_sundays": False, "send_window_start": "08:00"})
    assert _run(org, now=NOW.replace(hour=9)).ran
    client.patch("/settings", headers=h, json={"reminders_mode": "off"})
    assert "turned off" in _run(org, now=NOW + timedelta(days=1)).reason


def test_opt_in_states_language_and_custom_schedule(client, org):
    org, h = org
    no_opt = _cust(client, h, "No Consent", opt_in=False)
    hindi = _cust(client, h, "Gupta Kirana", lang="hi", phone="9811111111")
    paused = _cust(client, h, "Paused Co", phone="9822222222")
    _inv(client, h, no_opt, "N-1", TODAY)
    _inv(client, h, hindi, "H-1", TODAY)
    _inv(client, h, paused, "P-1", TODAY, paused_until=None)
    p = client.get("/invoices", headers=h, params={"q": "P-1"}).json()["items"][0]
    client.patch(f"/invoices/{p['id']}", headers=h, json={"paused_until": (TODAY + timedelta(days=2)).isoformat()})
    d = _inv(client, h, paused, "D-1", TODAY)
    client.patch(f"/invoices/{d['id']}", headers=h, json={"status": "disputed"})
    res = _run(org)
    by = {i["invoice_number"]: i for i in res.items}
    assert set(by) == {"N-1", "H-1"}
    assert by["N-1"]["status"] == "skipped" and "opted in" in by["N-1"]["reason"]
    assert by["H-1"]["language"] == "hi" and "नमस्ते" in by["H-1"]["content"]

    # owner changes the schedule: only a +1 rule
    for r in client.get("/reminder-rules", headers=h).json():
        client.delete(f"/reminder-rules/{r['id']}", headers=h)
    client.post("/reminder-rules", headers=h, json={"offset_days": 1, "template_name": "payment_reminder_overdue"})
    c = _cust(client, h, "One Day Late", phone="9833333333")
    _inv(client, h, c, "L-1", TODAY - timedelta(days=1))
    assert [i["invoice_number"] for i in _run(org).items] == ["L-1"]


def test_open_promise_blocks_reminder(client, org):
    from app.models import Promise

    org, h = org
    c = _cust(client, h, "Promise Co")
    inv = _inv(client, h, c, "PR-1", TODAY - timedelta(days=3))
    with tenant_session(uuid.UUID(org)) as db:
        db.add(Promise(org_id=uuid.UUID(org), invoice_id=uuid.UUID(inv["id"]), promised_date=TODAY + timedelta(days=2)))
    assert _run(org).items == []


class FakeWA:
    def __init__(self):
        self.sent = []

    def send_template(self, to, name, language, params):
        self.sent.append(("template", to, name, language, params))
        return f"wamid.{len(self.sent)}"

    def send_text(self, to, body):
        self.sent.append(("text", to, body))
        return f"wamid.t{len(self.sent)}"

    def close(self):
        pass


def connect_whatsapp(client, h, pnid="1234567890"):
    r = client.put("/integrations/whatsapp", headers=h, json={"phone_number_id": pnid,
                                                             "access_token": "EAAG" + "x" * 40, "verify": False})
    assert r.status_code == 200, r.text
    assert "access_token" not in r.text
    return r.json()


def test_live_send_uses_template_params_and_rate_limit(client, org, monkeypatch):
    org, h = org
    fake = FakeWA()
    monkeypatch.setattr(sending.whatsapp, "WhatsAppClient", lambda integ: fake)
    connect_whatsapp(client, h)
    client.patch("/settings", headers=h, json={"reminders_mode": "live", "max_messages_per_minute": 2})
    for n in range(3):
        c = _cust(client, h, f"Live {n}", phone=f"98444444{n:02d}")
        _inv(client, h, c, f"LV-{n}", TODAY)
    res = _run(org)
    assert len(res.queued) == 3
    statuses = []
    for iid in res.queued:
        with tenant_session(uuid.UUID(org)) as db:
            try:
                statuses.append(sending.send_queued(db, uuid.UUID(org), iid))
            except sending.RateLimited:
                statuses.append("rate_limited")
    assert statuses.count("sent") == 2 and statuses.count("rate_limited") == 1
    kind, to, name, lang, params = fake.sent[0]
    assert to.startswith("91") and name == "payment_reminder_due" and lang == "en"
    assert params[0] == "Live 0" and params[1] == "LV-0"


def test_send_rechecks_invoice_before_sending(client, org, monkeypatch):
    org, h = org
    fake = FakeWA()
    monkeypatch.setattr(sending.whatsapp, "WhatsAppClient", lambda integ: fake)
    connect_whatsapp(client, h)
    client.patch("/settings", headers=h, json={"reminders_mode": "live"})
    c = _cust(client, h, "Paid Meanwhile")
    inv = _inv(client, h, c, "PM-1", TODAY)
    res = _run(org)
    client.post(f"/invoices/{inv['id']}/payments", headers=h, json={"amount_paise": 118000})
    with tenant_session(uuid.UUID(org)) as db:
        assert sending.send_queued(db, uuid.UUID(org), res.queued[0]) == "skipped"
    assert fake.sent == []


def test_run_endpoint_requires_admin_and_task_requires_org(client, org):
    org, h = org
    r = client.post("/reminders/run", headers=h, params={"ignore_window": True})
    assert r.status_code == 200 and r.json()["mode"] == "dry_run"
    assert client.get("/reminders/preview", headers=h).status_code == 200
    with pytest.raises(MissingOrgId):
        run_reminders()


# ---------------------------------------------------------------- webhooks
def signed(payload: dict, secret="test-app-secret"):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}


def wa_payload(pnid, statuses=(), messages=(), contacts=()):
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": pnid},
        "statuses": list(statuses), "messages": list(messages), "contacts": list(contacts)}}]}]}


def test_webhook_verify_and_signature(client):
    ok = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "test-verify-token",
                                                  "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                    "hub.challenge": "42"}).status_code == 403
    raw, hdr = signed(wa_payload("1"), secret="wrong")
    assert client.post("/webhooks/whatsapp", content=raw, headers=hdr).status_code == 401
    assert client.post("/webhooks/whatsapp", content=b"{}").status_code == 401


def test_delivery_statuses_never_downgrade_and_stay_in_org(client, monkeypatch):
    fake = FakeWA()
    monkeypatch.setattr(sending.whatsapp, "WhatsAppClient", lambda integ: fake)
    a, ha = make_org(client, "a-wa@example.com", "A WA")
    b, hb = make_org(client, "b-wa@example.com", "B WA")
    connect_whatsapp(client, ha, "111111")
    connect_whatsapp(client, hb, "222222")
    for o, h in ((a, ha), (b, hb)):
        client.patch("/settings", headers=h, json={"reminders_mode": "live"})
        c = _cust(client, h, "Same Name")
        _inv(client, h, c, "X-1", TODAY)
        res = _run(o)
        with tenant_session(uuid.UUID(o)) as db:
            sending.send_queued(db, uuid.UUID(o), res.queued[0])
    wamid_a = "wamid.1"  # org A's first send; org B's message also got id wamid.2
    # org B's phone number id + org A's message id: must not touch org A
    raw, hdr = signed(wa_payload("222222", statuses=[{"id": wamid_a, "status": "read", "timestamp": "1"}]))
    assert client.post("/webhooks/whatsapp", content=raw, headers=hdr).status_code == 200
    assert _interactions(a)[0].status == "sent"
    for st in ("read", "delivered"):
        raw, hdr = signed(wa_payload("111111", statuses=[{"id": wamid_a, "status": st, "timestamp": "2"}]))
        client.post("/webhooks/whatsapp", content=raw, headers=hdr)
    assert _interactions(a)[0].status == "read"


def test_same_whatsapp_number_cannot_join_two_orgs(client):
    _, ha = make_org(client, "dup1@example.com", "Dup One")
    _, hb = make_org(client, "dup2@example.com", "Dup Two")
    connect_whatsapp(client, ha, "999999")
    r = client.put("/integrations/whatsapp", headers=hb, json={"phone_number_id": "999999",
                                                              "access_token": "EAAG" + "y" * 40, "verify": False})
    assert r.status_code == 409
