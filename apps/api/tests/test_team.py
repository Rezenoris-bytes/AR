"""Team invites by link, roles, removing members, password reset links."""
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import create_engine, text

from tests.conftest import APP_URL, make_org


def tok(link: str) -> str:
    return parse_qs(urlparse(link).query)["token"][0]


def signup(client, email, pw="longenough1"):
    r = client.post("/auth/signup", json={"email": email, "password": pw})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def org(client):
    org_id, h = make_org(client, "boss@shop.in", "Shop")
    return org_id, h


def invite(client, h, email, role="member"):
    r = client.post("/org/invites", json={"email": email, "role": role}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_invite_flow(client, org):
    org_id, h = org
    created = invite(client, h, "Ravi@Shop.in", "member")
    assert created["link"].startswith("http") and "/invite?token=" in created["link"]
    assert [i["email"] for i in client.get("/org/invites", headers=h).json()] == ["ravi@shop.in"]

    t = tok(created["link"])
    p = client.get("/invites/preview", params={"token": t}).json()  # no login needed
    assert p == {"org_name": "Shop", "email": "ravi@shop.in", "role": "member", "status": "valid"}

    ravi = signup(client, "ravi@shop.in")
    r = client.post("/invites/accept", json={"token": t}, headers=ravi)
    assert r.status_code == 200 and r.json()["id"] == org_id
    me = client.get("/me", headers=ravi).json()
    assert [(m["org"]["id"], m["role"]) for m in me["memberships"]] == [(org_id, "member")]
    # ravi can now read the org's data
    assert client.get("/customers", headers={**ravi, "X-Org-Id": org_id}).status_code == 200
    # link is single-use and no longer pending
    assert client.post("/invites/accept", json={"token": t}, headers=ravi).status_code == 410
    assert client.get("/org/invites", headers=h).json() == []
    assert {m["email"] for m in client.get("/org/members", headers=h).json()} == {"boss@shop.in", "ravi@shop.in"}


def test_invite_only_for_the_invited_email(client, org):
    _, h = org
    t = tok(invite(client, h, "anita@shop.in")["link"])
    other = signup(client, "stranger@x.in")
    r = client.post("/invites/accept", json={"token": t}, headers=other)
    assert r.status_code == 403 and "anita@shop.in" in r.json()["detail"]
    assert client.get("/me", headers=other).json()["memberships"] == []


def test_revoked_bad_and_duplicate_invites(client, org):
    _, h = org
    inv = invite(client, h, "x@shop.in")
    assert client.delete(f"/org/invites/{inv['invite']['id']}", headers=h).status_code == 204
    x = signup(client, "x@shop.in")
    assert client.post("/invites/accept", json={"token": tok(inv["link"])}, headers=x).status_code == 410
    assert client.post("/invites/accept", json={"token": "nonsense-token-123"}, headers=x).status_code == 404
    assert client.post("/org/invites", json={"email": "boss@shop.in"}, headers=h).status_code == 409
    assert client.post("/org/invites", json={"email": "y@shop.in", "role": "owner"}, headers=h).status_code == 422


def test_members_and_viewers_cannot_invite(client, org):
    org_id, h = org
    t = tok(invite(client, h, "v@shop.in", "viewer")["link"])
    v = signup(client, "v@shop.in")
    client.post("/invites/accept", json={"token": t}, headers=v)
    vh = {**v, "X-Org-Id": org_id}
    assert client.post("/org/invites", json={"email": "z@shop.in"}, headers=vh).status_code == 403
    assert client.get("/org/invites", headers=vh).status_code == 403


def _join(client, h, org_id, email, role):
    t = tok(invite(client, h, email, role)["link"])
    u = signup(client, email)
    assert client.post("/invites/accept", json={"token": t}, headers=u).status_code == 200
    me = client.get("/me", headers=u).json()
    return me["id"], {**u, "X-Org-Id": org_id}


def test_roles_and_removal_rules(client, org):
    org_id, h = org
    boss_id = client.get("/me", headers=h).json()["id"]
    admin_id, ah = _join(client, h, org_id, "adm@shop.in", "admin")
    mem_id, mh = _join(client, h, org_id, "mem@shop.in", "member")

    assert client.patch(f"/org/members/{mem_id}", json={"role": "viewer"}, headers=ah).json()["role"] == "viewer"
    # admin can't touch the owner or make owners
    assert client.patch(f"/org/members/{boss_id}", json={"role": "member"}, headers=ah).status_code == 403
    assert client.patch(f"/org/members/{mem_id}", json={"role": "owner"}, headers=ah).status_code == 403
    assert client.delete(f"/org/members/{boss_id}", headers=ah).status_code == 403
    # last owner can't step down
    assert client.patch(f"/org/members/{boss_id}", json={"role": "admin"}, headers=h).status_code == 409
    # removal cuts access
    assert client.delete(f"/org/members/{mem_id}", headers=ah).status_code == 204
    assert client.get("/customers", headers=mh).status_code == 403
    assert client.delete(f"/org/members/{admin_id}", headers=h).status_code == 204


def test_reset_link_flow(client, org):
    org_id, h = org
    mem_id, _ = _join(client, h, org_id, "forgot@shop.in", "member")
    r = client.post(f"/org/members/{mem_id}/reset-link", headers=h)
    assert r.status_code == 200 and "/reset-password?token=" in r.json()["link"]
    t = tok(r.json()["link"])
    assert client.post("/auth/reset-password", json={"token": t, "password": "short"}).status_code == 422
    r2 = client.post("/auth/reset-password", json={"token": t, "password": "brandnew123"})
    assert r2.status_code == 200 and r2.json()["access_token"]
    assert client.post("/auth/login", json={"email": "forgot@shop.in", "password": "longenough1"}).status_code == 401
    assert client.post("/auth/login", json={"email": "forgot@shop.in", "password": "brandnew123"}).status_code == 200
    # one use only
    assert client.post("/auth/reset-password", json={"token": t, "password": "another123"}).status_code == 400


def test_reset_link_permissions(client, org):
    org_id, h = org
    boss_id = client.get("/me", headers=h).json()["id"]
    _, ah = _join(client, h, org_id, "adm2@shop.in", "admin")
    mem_id, mh = _join(client, h, org_id, "mem2@shop.in", "member")
    assert client.post(f"/org/members/{boss_id}/reset-link", headers=ah).status_code == 403  # admin -> owner
    assert client.post(f"/org/members/{mem_id}/reset-link", headers=mh).status_code == 403   # member
    other_org, oh = make_org(client, "other@x.in", "Other")
    assert client.post(f"/org/members/{mem_id}/reset-link", headers=oh).status_code == 404   # not their member


def test_app_cannot_mint_reset_for_arbitrary_user(client, org):
    """Even raw SQL as app_user can't create a reset link outside the owner/admin rule."""
    _, h = org
    stranger = signup(client, "s@x.in")
    sid = client.get("/me", headers=stranger).json()["id"]
    eng = create_engine(APP_URL)
    with eng.begin() as c:
        assert c.scalar(text("SELECT create_password_reset(:u, :h, now() + interval '1 hour')"),
                        {"u": sid, "h": "a" * 64}) is False
        with pytest.raises(Exception, match="permission denied"):
            c.execute(text("SELECT * FROM password_resets")).all()
    with eng.begin() as c, pytest.raises(Exception, match="permission denied"):
        c.execute(text("SELECT admin_create_password_reset('s@x.in', :h, now())"), {"h": "b" * 64})
    eng.dispose()


def test_change_password(client):
    h = signup(client, "cp@x.in")
    assert client.post("/auth/change-password", json={"current_password": "wrong", "new_password": "newpass123"},
                       headers=h).status_code == 400
    assert client.post("/auth/change-password", json={"current_password": "longenough1",
                                                       "new_password": "newpass123"}, headers=h).status_code == 204
    assert client.post("/auth/login", json={"email": "cp@x.in", "password": "newpass123"}).status_code == 200


def test_server_reset_command(client, capsys):
    signup(client, "owner@solo.in")
    from scripts.reset_link import main
    assert main("owner@solo.in") == 0
    link = capsys.readouterr().out.strip()
    assert client.post("/auth/reset-password", json={"token": tok(link), "password": "fromserver1"}).status_code == 200
    assert main("nobody@solo.in") == 1
