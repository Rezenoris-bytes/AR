import uuid

import jwt

from app.db import tenant_session
from app.models import Membership
from tests.conftest import auth, make_org


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "database": "ok", "redis": "ok"}


def test_missing_or_bad_token_401(client):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    forged = jwt.encode({"sub": str(uuid.uuid4()), "aud": "authenticated"}, "wrong-secret" * 4, algorithm="HS256")
    assert client.get("/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_no_membership_is_403(client):
    assert client.get("/customers", headers=auth("newbie@example.com")).status_code == 403


def test_signup_flow_creates_owner_and_defaults(client):
    org_id, h = make_org(client, "founder@example.com", "Sharma Distributors")
    me = client.get("/me", headers=auth("founder@example.com")).json()
    assert [(m["org"]["id"], m["role"]) for m in me["memberships"]] == [(org_id, "owner")]
    assert client.get("/org", headers=h).json()["name"] == "Sharma Distributors"


def test_multi_org_user_must_choose(client):
    o1, _ = make_org(client, "ca@example.com", "Client One")
    o2, _ = make_org(client, "ca@example.com", "Client Two")
    assert client.get("/customers", headers=auth("ca@example.com")).status_code == 403
    client.post("/customers", json={"name": "Only in two"}, headers=auth("ca@example.com", o2))
    assert client.get("/customers", headers=auth("ca@example.com", o1)).json()["total"] == 0
    assert client.get("/customers", headers=auth("ca@example.com", o2)).json()["total"] == 1


def _add_member(client, org_id, email, role):
    client.get("/me", headers=auth(email))  # creates user row
    from app.auth import mint_dev_token, verify_token

    uid = verify_token(mint_dev_token(email)).user_id
    with tenant_session(uuid.UUID(org_id)) as db:
        db.add(Membership(org_id=uuid.UUID(org_id), user_id=uid, role=role))
    return uid


def test_roles_enforced(client):
    org_id, owner_h = make_org(client, "boss@example.com", "Gupta Wholesale")
    _add_member(client, org_id, "viewer@example.com", "viewer")
    _add_member(client, org_id, "member@example.com", "member")
    v, m = auth("viewer@example.com"), auth("member@example.com")

    assert client.get("/customers", headers=v).status_code == 200
    assert client.post("/customers", json={"name": "X"}, headers=v).status_code == 403
    cid = client.post("/customers", json={"name": "X"}, headers=m).json()["id"]
    assert client.delete(f"/customers/{cid}", headers=m).status_code == 403  # admin+ only
    assert client.get("/audit-logs", headers=m).status_code == 403
    assert client.delete(f"/customers/{cid}", headers=owner_h).status_code == 204
    assert len(client.get("/org/members", headers=v).json()) == 3


def test_validation_phone_and_amounts(client):
    _, h = make_org(client, "v@example.com", "Validate Co")
    r = client.post("/customers", json={"name": "A", "phone_e164": "098765 43210"}, headers=h)
    assert r.json()["phone_e164"] == "+919876543210"
    assert client.post("/customers", json={"name": "B", "phone_e164": "12345"}, headers=h).status_code == 422
    cid = r.json()["id"]
    bad = {"customer_id": cid, "number": "1", "issue_date": "2026-11-10", "due_date": "2026-11-01", "amount_paise": 100}
    assert client.post("/invoices", json=bad, headers=h).status_code == 422
    ok = {**bad, "due_date": "2026-12-01"}
    assert client.post("/invoices", json=ok, headers=h).status_code == 201
    assert client.post("/invoices", json=ok, headers=h).status_code == 409  # unique per org


def test_opt_in_records_timestamp(client):
    _, h = make_org(client, "o@example.com", "OptIn Co")
    c = client.post("/customers", json={"name": "A"}, headers=h).json()
    assert c["opt_in_at"] is None
    c = client.patch(f"/customers/{c['id']}", json={"whatsapp_opt_in": True}, headers=h).json()
    assert c["opt_in_at"] and c["opt_in_source"] == "manual"


def test_dev_token_disabled_in_production(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "env", "production")
    assert client.post("/auth/dev-token", json={"email": "a@b.co"}).status_code == 404
