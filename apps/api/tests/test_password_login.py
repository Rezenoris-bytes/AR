"""Built-in email + password login."""
import pytest
from sqlalchemy import create_engine, text

from app.auth import check_password, hash_password
from app.config import get_settings
from tests.conftest import APP_URL


@pytest.fixture(autouse=True)
def _clear_limits():
    import redis

    r = redis.Redis.from_url(get_settings().redis_url)
    for k in r.scan_iter("login-fail:*"):
        r.delete(k)
    yield
    r.close()


def test_hash_roundtrip():
    h = hash_password("correct horse")
    assert h.startswith("scrypt$") and "correct horse" not in h
    assert check_password("correct horse", h)
    assert not check_password("wrong", h)
    assert not check_password("x", "garbage")


def test_signup_then_login_then_use_the_api(client):
    r = client.post("/auth/signup", json={"email": "Owner@Shop.in", "password": "longenough1"})
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = client.get("/me", headers=h).json()
    assert me["email"] == "owner@shop.in" and me["memberships"] == []
    assert client.post("/orgs", json={"name": "Shop"}, headers=h).status_code in (200, 201)

    r = client.post("/auth/login", json={"email": "owner@shop.in", "password": "longenough1"})
    assert r.status_code == 200
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/me", headers=h2).json()["id"] == me["id"]


def test_wrong_password_and_unknown_email_look_the_same(client):
    client.post("/auth/signup", json={"email": "a@b.in", "password": "longenough1"})
    bad = client.post("/auth/login", json={"email": "a@b.in", "password": "nope"})
    unknown = client.post("/auth/login", json={"email": "who@b.in", "password": "nope"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()


def test_duplicate_and_short_passwords_refused(client):
    assert client.post("/auth/signup", json={"email": "d@b.in", "password": "longenough1"}).status_code == 201
    assert client.post("/auth/signup", json={"email": "D@b.in", "password": "otherpass1"}).status_code == 409
    assert client.post("/auth/signup", json={"email": "e@b.in", "password": "short"}).status_code == 422


def test_repeated_failures_lock_the_email(client):
    client.post("/auth/signup", json={"email": "l@b.in", "password": "longenough1"})
    for _ in range(10):
        assert client.post("/auth/login", json={"email": "l@b.in", "password": "bad"}).status_code == 401
    r = client.post("/auth/login", json={"email": "l@b.in", "password": "longenough1"})
    assert r.status_code == 429


def test_signup_can_be_closed(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    assert client.post("/auth/signup", json={"email": "x@b.in", "password": "longenough1"}).status_code == 403


def test_app_user_cannot_read_password_hashes(client):
    client.post("/auth/signup", json={"email": "h@b.in", "password": "longenough1"})
    eng = create_engine(APP_URL)
    with eng.connect() as c:
        with pytest.raises(Exception, match="permission denied"):
            c.execute(text("SELECT password_hash FROM user_credentials")).all()
    eng.dispose()
