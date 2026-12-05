"""Test setup: a fresh database, migrated as app_owner; the API runs as app_user (RLS on)."""
import os

PG_HOST = os.environ.get("TEST_PG_HOST", "localhost")
TEST_DB = os.environ.get("TEST_DB", "collect_test")
OWNER_URL = f"postgresql+psycopg://app_owner:app_owner@{PG_HOST}:5432/{TEST_DB}"
APP_URL = f"postgresql+psycopg://app_user:app_user@{PG_HOST}:5432/{TEST_DB}"
os.environ.update(
    ENV="test",
    DATABASE_URL=APP_URL,
    MIGRATION_DATABASE_URL=OWNER_URL,
    SUPABASE_JWT_SECRET="test-secret-at-least-32-bytes-long!!",
    AUTH_DEV_MODE="true",
    CELERY_EAGER="true",
    STORAGE_DIR=os.path.join(os.environ.get("TMPDIR", "/tmp"), "collect-test-storage"),
    SECRETS_ENCRYPTION_KEY="kQ4sP1a8h0m3Tq0W5n1p2c3r4s5t6u7v8w9x0y1z2A0=",
    ZOHO_CLIENT_ID="",
    ZOHO_CLIENT_SECRET="",
    WHATSAPP_APP_SECRET="test-app-secret",
    WHATSAPP_VERIFY_TOKEN="test-verify-token",
    ANTHROPIC_API_KEY="",
)

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.auth import mint_dev_token

HERE = os.path.dirname(os.path.dirname(__file__))


@pytest.fixture(scope="session")
def owner_engine():
    admin = create_engine(
        f"postgresql+psycopg://app_owner:app_owner@{PG_HOST}:5432/postgres", isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        c.execute(text(f"CREATE DATABASE {TEST_DB} OWNER app_owner"))
    admin.dispose()
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "migrations"))
    cfg.attributes["url"] = OWNER_URL
    command.upgrade(cfg, "head")
    eng = create_engine(OWNER_URL)
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def clean_db(owner_engine):
    yield
    with owner_engine.begin() as c:
        tables = c.execute(text(
            "SELECT string_agg(quote_ident(tablename), ',') FROM pg_tables "
            "WHERE schemaname='public' AND tablename <> 'alembic_version'"
        )).scalar()
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def app_engine(owner_engine):
    eng = create_engine(APP_URL)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def client(owner_engine):
    from app.main import app

    with TestClient(app) as c:
        yield c


def auth(email: str, org_id=None) -> dict:
    h = {"Authorization": f"Bearer {mint_dev_token(email)}"}
    if org_id:
        h["X-Org-Id"] = str(org_id)
    return h


def make_org(client, email: str, name: str) -> tuple[str, dict]:
    r = client.post("/orgs", json={"name": name}, headers=auth(email))
    assert r.status_code == 201, r.text
    org_id = r.json()["id"]
    return org_id, auth(email, org_id)
