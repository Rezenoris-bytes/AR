"""Phase 6/7: inbound replies -> AI actions / human inbox, payments, promises, dashboard reconciliation."""
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.db import tenant_session
from app.models import Interaction, Promise
from app.services import ai, replies
from app.services.clock import org_today
from app.services.promises import mark_missed
from tests.conftest import make_org
from tests.test_reminders import connect_whatsapp, signed, wa_payload


class FakeClassifier:
    def __init__(self, **result):
        self.result = result
        self.seen = []

    def classify(self, ctx):
        self.seen.append(ctx)
        return ai.ReplyClassification(**{"language": "hinglish", "reason": "test", **self.result})


@pytest.fixture
def setup(client, monkeypatch):
    org, h = make_org(client, "reply@example.com", "Reply Traders")
    connect_whatsapp(client, h, "555000")
    c = client.post("/customers", headers=h, json={"name": "Verma Stores", "phone_e164": "9876500001",
                                                   "whatsapp_opt_in": True}).json()
    today = date.today()
    inv = client.post("/invoices", headers=h, json={"customer_id": c["id"], "number": "R-1",
                                                    "issue_date": (today - timedelta(days=40)).isoformat(),
                                                    "due_date": (today - timedelta(days=10)).isoformat(),
                                                    "amount_paise": 2500000}).json()
    return org, h, c, inv


def inbound(client, text, wamid="wamid.in1", phone="919876500001", pnid="555000"):
    raw, hdr = signed(wa_payload(pnid, messages=[{"from": phone, "id": wamid, "timestamp": "1700000000",
                                                  "type": "text", "text": {"body": text}}]))
    r = client.post("/webhooks/whatsapp", content=raw, headers=hdr)
    assert r.status_code == 200, r.text


def use(monkeypatch, **result):
    fake = FakeClassifier(**result)
    monkeypatch.setattr(ai, "get_classifier", lambda: fake)
    return fake


def _msgs(org, direction="in"):
    with tenant_session(uuid.UUID(org)) as db:
        return db.scalars(select(Interaction).where(Interaction.direction == direction)
                          .order_by(Interaction.created_at)).all()


def test_promise_reply_records_promise_and_acknowledges(client, setup, monkeypatch):
    org, h, c, inv = setup
    when = (date.today() + timedelta(days=4)).isoformat()
    fake = use(monkeypatch, intent="promise", confidence=0.93, promised_date=when, promised_amount="25000")
    inbound(client, "Sir 4 din mein payment kar denge")
    assert fake.seen[0].invoice_number == "R-1" and fake.seen[0].outstanding == "₹25,000.00"
    msg = _msgs(org)[0]
    assert msg.intent == "promise" and not msg.needs_human
    promises = client.get("/promises", headers=h).json()
    assert promises[0]["promised_date"] == when and promises[0]["amount_paise"] == 2500000
    ack = _msgs(org, "out")
    assert ack[0].status == "dry_run" and "noted" in ack[0].content
    inbound(client, "Sir 4 din mein payment kar denge")  # Meta retry: same wamid -> ignored
    assert len(_msgs(org)) == 1


@pytest.mark.parametrize("result,expect_human", [
    ({"intent": "promise", "confidence": 0.55, "promised_date": "2026-12-20"}, True),  # low confidence
    ({"intent": "promise", "confidence": 0.95, "promised_date": "2020-01-01"}, True),  # date in the past
    ({"intent": "other", "confidence": 0.9}, True),
    ({"intent": "question", "confidence": 0.9}, False),  # auto-reply inside 24h
])
def test_routing_to_human_inbox(client, setup, monkeypatch, result, expect_human):
    org, h, c, inv = setup
    use(monkeypatch, **result)
    inbound(client, "hello")
    assert _msgs(org)[0].needs_human is expect_human
    assert (client.get("/inbox", headers=h).json()["total"] == 1) is expect_human


def test_dispute_stops_reminders_and_paid_claim_pauses(client, setup, monkeypatch):
    org, h, c, inv = setup
    use(monkeypatch, intent="dispute", confidence=0.9, reason="5 cartons damaged")
    inbound(client, "5 carton damage aaye the, rate bhi galat hai")
    assert client.get(f"/invoices/{inv['id']}", headers=h).json()["status"] == "disputed"
    d = client.get("/disputes", headers=h).json()
    assert d[0]["reason"] == "5 cartons damaged"
    assert client.get("/inbox", headers=h).json()["items"][0]["intent"] == "dispute"
    r = client.post(f"/disputes/{d[0]['id']}/resolve", headers=h, json={"resolution": "Credit note issued"})
    assert r.status_code == 204
    assert client.get(f"/invoices/{inv['id']}", headers=h).json()["status"] == "pending"

    use(monkeypatch, intent="paid_claim", confidence=0.95)
    inbound(client, "Payment kar diya hai UTR 1234", wamid="wamid.in2")
    paused = client.get(f"/invoices/{inv['id']}", headers=h).json()["paused_until"]
    assert paused == (org_today_(org) + timedelta(days=3)).isoformat()


def org_today_(org):
    with tenant_session(uuid.UUID(org)) as db:
        return org_today(db, uuid.UUID(org))


def test_no_ai_key_or_ai_disabled_goes_to_inbox(client, setup, monkeypatch):
    org, h, c, inv = setup
    monkeypatch.setattr(ai, "get_classifier", lambda: None)
    inbound(client, "kab tak bhejna hai?")
    assert _msgs(org)[0].needs_human and _msgs(org)[0].intent is None


def test_stop_opts_out(client, setup, monkeypatch):
    org, h, c, inv = setup
    use(monkeypatch, intent="other", confidence=0.99)
    inbound(client, "STOP")
    cust = client.get(f"/customers/{c['id']}", headers=h).json()
    assert cust["whatsapp_opt_in"] is False and cust["opt_in_source"] == "opted_out_via_whatsapp"


def test_unknown_number_and_unknown_phone_id_are_ignored(client, setup, monkeypatch):
    org, h, c, inv = setup
    use(monkeypatch, intent="other", confidence=0.99)
    inbound(client, "hi", phone="919000000000")
    inbound(client, "hi", pnid="404404", wamid="wamid.x")
    assert _msgs(org) == []


def test_inbox_resolution_actions(client, setup, monkeypatch):
    org, h, c, inv = setup
    use(monkeypatch, intent="other", confidence=0.3)
    inbound(client, "call me")
    item = client.get("/inbox", headers=h).json()["items"][0]
    assert item["can_reply_free_form"] is True
    r = client.post(f"/inbox/{item['id']}/resolve", headers=h, json={"action": "paid", "amount_paise": 1000000,
                                                                     "reference": "UTR99"})
    assert r.status_code == 200, r.text
    got = client.get(f"/invoices/{inv['id']}", headers=h).json()
    assert got["status"] == "partially_paid" and got["outstanding_paise"] == 1500000
    assert client.get("/inbox", headers=h).json()["total"] == 0
    inbound(client, "ok", wamid="wamid.in3")
    item = client.get("/inbox", headers=h).json()["items"][0]
    r = client.post(f"/inbox/{item['id']}/resolve", headers=h, json={"action": "reply", "reply_text": "Thanks!"})
    assert r.status_code == 200
    assert _msgs(org, "out")[-1].content == "Thanks!"


def test_reply_outside_24h_is_blocked(client, setup, monkeypatch):
    org, h, c, inv = setup
    use(monkeypatch, intent="other", confidence=0.3)
    inbound(client, "?")
    with tenant_session(uuid.UUID(org)) as db:
        m = db.scalars(select(Interaction)).one()
        m.created_at = m.created_at - timedelta(hours=25)
    item = client.get("/inbox", headers=h).json()["items"][0]
    assert item["can_reply_free_form"] is False
    r = client.post(f"/inbox/{item['id']}/resolve", headers=h, json={"action": "reply", "reply_text": "hi"})
    assert r.status_code == 409


def test_overpayment_recorded_and_missed_promise(client, setup):
    org, h, c, inv = setup
    p = client.post(f"/invoices/{inv['id']}/payments", headers=h, json={"amount_paise": 2600000}).json()
    assert p["excess_paise"] == 100000
    assert client.get(f"/invoices/{inv['id']}", headers=h).json()["status"] == "paid"

    inv2 = client.post("/invoices", headers=h, json={"customer_id": c["id"], "number": "R-2",
                                                     "issue_date": "2026-09-01", "due_date": "2026-10-01",
                                                     "amount_paise": 50000}).json()
    with tenant_session(uuid.UUID(org)) as db:
        db.add(Promise(org_id=uuid.UUID(org), invoice_id=uuid.UUID(inv2["id"]),
                       promised_date=org_today(db, uuid.UUID(org)) - timedelta(days=1)))
    with tenant_session(uuid.UUID(org)) as db:
        assert mark_missed(db, uuid.UUID(org)) == {"kept": 0, "missed": 1}
    assert client.get("/promises", headers=h, params={"status": "missed"}).json()[0]["invoice_number"] == "R-2"


def test_dashboard_numbers_reconcile(client, setup):
    org, h, c, inv = setup
    today = date.today()
    client.patch("/settings", headers=h, json={"aging_buckets": [15, 45]})
    for n, (days, amt) in enumerate([(-5, 10001), (3, 20002), (20, 30003), (100, 40004)]):
        client.post("/invoices", headers=h, json={"customer_id": c["id"], "number": f"D-{n}",
                                                  "issue_date": (today - timedelta(days=200)).isoformat(),
                                                  "due_date": (today - timedelta(days=days)).isoformat(),
                                                  "amount_paise": amt})
    client.post(f"/invoices/{inv['id']}/payments", headers=h, json={"amount_paise": 333})
    d = client.get("/dashboard", headers=h).json()
    listed = client.get("/invoices", headers=h, params={"open_only": True, "limit": 500}).json()["items"]
    assert d["cards"]["outstanding_paise"] == sum(i["outstanding_paise"] for i in listed)
    assert sum(b["amount_paise"] for b in d["aging"]) == d["cards"]["outstanding_paise"]
    assert [b["key"] for b in d["aging"]] == ["current", "0_15", "16_45", "45_plus"]
    assert d["cards"]["collected_this_month_paise"] == 333
    assert d["cards"]["overdue_paise"] == sum(i["outstanding_paise"] for i in listed if i["days_overdue"] > 0)
    tl = client.get(f"/customers/{c['id']}/timeline", headers=h).json()
    assert tl["outstanding_paise"] == d["cards"]["outstanding_paise"]
    assert tl["timeline"][0]["kind"] == "payment"


def test_handle_reply_is_isolated(client, setup, monkeypatch):
    org, h, c, inv = setup
    use(monkeypatch, intent="other", confidence=0.3)
    inbound(client, "hello")
    mid = _msgs(org)[0].id
    other, _ = make_org(client, "other-r@example.com", "Other R")
    with tenant_session(uuid.UUID(other)) as db:
        assert replies.handle_reply(db, uuid.UUID(other), mid, FakeClassifier(intent="promise", confidence=1)) == {
            "skipped": True}


@pytest.mark.skipif(not __import__("os").environ.get("ANTHROPIC_LIVE_KEY"), reason="live AI eval needs ANTHROPIC_LIVE_KEY")
def test_live_reply_eval_at_least_90_percent(monkeypatch):
    import os

    from scripts import eval_replies

    monkeypatch.setattr("app.services.ai.get_settings",
                        lambda: type("S", (), {"anthropic_api_key": os.environ["ANTHROPIC_LIVE_KEY"],
                                               "ai_model": "claude-haiku-5-5"})())
    assert eval_replies.main() == 0


def test_duplicate_payment_reference_is_409_and_changes_nothing(client, setup):
    org, h, c, inv = setup
    url = f"/invoices/{inv['id']}/payments"
    assert client.post(url, headers=h, json={"amount_paise": 1000, "reference": "UTR123"}).status_code == 201
    r = client.post(url, headers=h, json={"amount_paise": 1000, "reference": "UTR123"})
    assert r.status_code == 409
    assert client.get(f"/invoices/{inv['id']}", headers=h).json()["amount_paid_paise"] == 1000
