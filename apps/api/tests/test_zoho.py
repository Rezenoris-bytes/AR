"""Zoho integration tests. No fake Zoho server: security logic is tested directly, and
`test_live_*` talks to the real Zoho Books API when ZOHO_LIVE_* credentials are provided."""
import os
import uuid

import pytest

from app.crypto import encrypt_json
from app.db import tenant_session
from app.models import OrgIntegration
from app.services import zoho
from tests.conftest import auth, make_org


def test_state_roundtrip_and_tamper():
    org, user = uuid.uuid4(), uuid.uuid4()
    s = zoho.make_state(org, user)
    assert zoho.read_state(s) == (org, user)
    with pytest.raises(zoho.ZohoError):
        zoho.read_state(s[:-4] + "AAAA")
    with pytest.raises(zoho.ZohoError):
        zoho.read_state("not-a-state")


def test_state_expires(monkeypatch):
    s = zoho.make_state(uuid.uuid4(), uuid.uuid4())
    import time
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 601)
    with pytest.raises(zoho.ZohoError):
        zoho.read_state(s)


def test_accounts_server_allowlist():
    assert zoho._accounts_server("https://accounts.zoho.in") == "https://accounts.zoho.in"
    assert zoho._accounts_server("https://accounts.zoho.com") == "https://accounts.zoho.com"
    for evil in ("https://evil.com", "https://accounts.zoho.in.evil.com/x", "http://accounts.zoho.in",
                 "https://accounts.zoho.in/../x", None):
        assert zoho._accounts_server(evil) == "https://accounts.zoho.in"


def test_authorize_requires_config_and_admin(client):
    _, h = make_org(client, "z@example.com", "Zoho Co")
    assert client.get("/integrations/zoho", headers=h).json()["status"] == "disconnected"
    assert client.post("/integrations/zoho/authorize", headers=h).status_code == 503  # no client id in tests


def test_authorize_url_points_to_india_dc(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "zoho_client_id", "1000.TEST")
    monkeypatch.setattr(get_settings(), "zoho_client_secret", "secret")
    _, h = make_org(client, "z2@example.com", "Zoho Co 2")
    url = client.post("/integrations/zoho/authorize", headers=h).json()["url"]
    assert url.startswith("https://accounts.zoho.in/oauth/v2/auth?")
    assert "access_type=offline" in url and "ZohoBooks.invoices.READ" in url and "state=" in url


def test_callback_rejects_bad_state_and_errors(client):
    r = client.get("/integrations/zoho/callback", params={"state": "junk", "code": "x"}, follow_redirects=False)
    assert r.status_code == 302 and "zoho=error" in r.headers["location"] and "expired" in r.headers["location"]
    r = client.get("/integrations/zoho/callback", params={"state": "junk", "error": "access_denied"},
                   follow_redirects=False)
    assert "access_denied" in r.headers["location"]


def test_callback_rejects_non_admin(client):
    org, _ = make_org(client, "own@example.com", "Owner Co")
    stranger = uuid.uuid4()  # valid signature, but not a member of the org
    st = zoho.make_state(uuid.UUID(org), stranger)
    r = client.get("/integrations/zoho/callback", params={"state": st, "code": "x"}, follow_redirects=False)
    assert "forbidden" in r.headers["location"]


def _fake_connection(org_id: str, zoho_org: str):
    with tenant_session(uuid.UUID(org_id)) as db:
        db.add(OrgIntegration(org_id=uuid.UUID(org_id), provider="zoho_books", external_account_id=zoho_org,
                              status="active", config={"zoho_org_name": "ACME"},
                              encrypted_credentials=encrypt_json({"refresh_token": "1000.SECRET-RT",
                                                                  "accounts_server": "https://accounts.zoho.in",
                                                                  "api_domain": "https://www.zohoapis.in"})))


def test_status_never_returns_credentials_and_is_isolated(client):
    a_org, a = make_org(client, "za@example.com", "Zoho A")
    b_org, b = make_org(client, "zb@example.com", "Zoho B")
    _fake_connection(a_org, "60000000001")
    body = client.get("/integrations/zoho", headers=a).text
    assert "SECRET-RT" not in body and "refresh" not in body and '"active"' in body
    assert client.get("/integrations/zoho", headers=b).json()["status"] == "disconnected"
    assert client.post("/integrations/zoho/sync", headers=b).status_code == 409


def test_same_zoho_org_cannot_link_two_tenants(client):
    a_org, _ = make_org(client, "la@example.com", "Link A")
    b_org, _ = make_org(client, "lb@example.com", "Link B")
    _fake_connection(a_org, "60000000009")
    with pytest.raises(Exception, match="duplicate key|unique"):
        _fake_connection(b_org, "60000000009")


def test_member_cannot_disconnect(client):
    org, _ = make_org(client, "dc@example.com", "DC Co")
    _fake_connection(org, "60000000010")
    from tests.test_auth_roles import _add_member
    _add_member(client, org, "mem@example.com", "member")
    assert client.delete("/integrations/zoho", headers=auth("mem@example.com")).status_code == 403


def test_resolver_finds_org_by_zoho_org_id(client, app_engine):
    from sqlalchemy import text
    org, _ = make_org(client, "rs@example.com", "Resolver Co")
    _fake_connection(org, "60000000077")
    with app_engine.begin() as c:
        got = c.execute(text("SELECT resolve_org_by_integration('zoho_books', '60000000077')")).scalar()
    assert str(got) == org


# ------------------------------------------------------------------ live (real Zoho)
LIVE = all(os.environ.get(k) for k in ("ZOHO_LIVE_CLIENT_ID", "ZOHO_LIVE_CLIENT_SECRET", "ZOHO_LIVE_REFRESH_TOKEN",
                                        "ZOHO_LIVE_ORG_ID"))


@pytest.mark.skipif(not LIVE, reason="set ZOHO_LIVE_* to run against real Zoho Books")
def test_live_sync_against_real_zoho(client, monkeypatch):
    from app.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "zoho_client_id", os.environ["ZOHO_LIVE_CLIENT_ID"])
    monkeypatch.setattr(s, "zoho_client_secret", os.environ["ZOHO_LIVE_CLIENT_SECRET"])
    org, h = make_org(client, "live@example.com", "Live Zoho Co")
    with tenant_session(uuid.UUID(org)) as db:
        db.add(OrgIntegration(org_id=uuid.UUID(org), provider="zoho_books", status="active",
                              external_account_id=os.environ["ZOHO_LIVE_ORG_ID"], config={},
                              encrypted_credentials=encrypt_json({
                                  "refresh_token": os.environ["ZOHO_LIVE_REFRESH_TOKEN"],
                                  "accounts_server": os.environ.get("ZOHO_LIVE_ACCOUNTS", "https://accounts.zoho.in"),
                                  "api_domain": os.environ.get("ZOHO_LIVE_API_DOMAIN", "https://www.zohoapis.in")})))
    res = client.post("/integrations/zoho/sync", headers=h).json()
    assert res["status"] == "done", res
    invs = client.get("/invoices", headers=h, params={"limit": 500}).json()["items"]
    assert all(i["source"] == "zoho" for i in invs)
    assert all(0 <= i["amount_paid_paise"] <= i["amount_paise"] for i in invs)
