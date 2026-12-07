"""Tenant isolation. These tests must never fail.

Org A and Org B each have a customer, an invoice and an interaction. Acting as
Org A we try to read/modify Org B's data through the API, through raw SQL as
app_user, and through Celery tasks.
"""
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.db import tenant_session
from app.models import Interaction
from app.worker import MissingOrgId, count_customers
from tests.conftest import auth, make_org

ALL_TENANT_TABLES = (
    "organizations", "memberships", "org_settings", "org_integrations", "customers", "invoices",
    "payments", "reminder_rules", "interactions", "promises", "disputes", "imports", "audit_logs",
    "custom_fields", "saved_views", "notes", "message_templates", "org_invites", "follow_ups",
)


def _seed_org(client, email, name):
    org_id, h = make_org(client, email, name)
    c = client.post("/customers", json={"name": f"{name} Traders", "phone_e164": "9876543210",
                                        "whatsapp_opt_in": True}, headers=h).json()
    inv = client.post("/invoices", json={"customer_id": c["id"], "number": "INV-001",
                                         "issue_date": "2026-11-01", "due_date": "2026-11-30",
                                         "amount_paise": 118000}, headers=h).json()
    assert client.post("/custom-fields", json={"entity": "invoice", "label": "Branch"}, headers=h).status_code == 201
    assert client.post("/saved-views", json={"name": "Chennai", "filters": {"custom": {"branch": "Chennai"}}},
                       headers=h).status_code == 201
    assert client.post("/notes", json={"invoice_id": inv["id"], "body": "Call Monday"}, headers=h).status_code == 201
    assert client.post("/org/invites", json={"email": f"new@{name.lower()}.in"}, headers=h).status_code == 201
    assert client.post("/follow-ups", json={"customer_id": c["id"], "title": "Call", "due_date": "2026-12-01"},
                       headers=h).status_code == 201
    with tenant_session(uuid.UUID(org_id)) as db:
        it = Interaction(org_id=uuid.UUID(org_id), customer_id=uuid.UUID(c["id"]),
                         invoice_id=uuid.UUID(inv["id"]), channel="whatsapp", direction="out",
                         content="Reminder", status="sent")
        db.add(it)
        db.flush()
        it_id = str(it.id)
    return {"org": org_id, "h": h, "customer": c["id"], "invoice": inv["id"], "interaction": it_id}


@pytest.fixture
def two_orgs(client):
    a = _seed_org(client, "owner-a@example.com", "Alpha")
    b = _seed_org(client, "owner-b@example.com", "Beta")
    return a, b


# ------------------------------------------------------------------- API
def test_lists_only_show_own_org(client, two_orgs):
    a, b = two_orgs
    for path, key in (("/customers", "customer"), ("/invoices", "invoice"),
                      ("/interactions", "interaction")):
        ids = [x["id"] for x in client.get(path, headers=a["h"]).json()["items"]]
        assert ids == [a[key]], path


@pytest.mark.parametrize("path,key", [("/customers/{}", "customer"), ("/invoices/{}", "invoice"),
                                      ("/interactions/{}", "interaction")])
def test_get_other_org_returns_404(client, two_orgs, path, key):
    a, b = two_orgs
    assert client.get(path.format(b[key]), headers=a["h"]).status_code == 404
    assert client.get(path.format(a[key]), headers=a["h"]).status_code == 200


def test_update_and_delete_other_org_returns_404(client, two_orgs):
    a, b = two_orgs
    assert client.patch(f"/customers/{b['customer']}", json={"name": "Hacked"},
                        headers=a["h"]).status_code == 404
    assert client.patch(f"/invoices/{b['invoice']}", json={"status": "written_off"},
                        headers=a["h"]).status_code == 404
    assert client.delete(f"/invoices/{b['invoice']}", headers=a["h"]).status_code == 404
    assert client.delete(f"/customers/{b['customer']}", headers=a["h"]).status_code == 404
    # B's data is untouched
    assert client.get(f"/customers/{b['customer']}", headers=b["h"]).json()["name"] == "Beta Traders"
    assert client.get(f"/invoices/{b['invoice']}", headers=b["h"]).json()["status"] == "pending"


def test_cannot_create_invoice_for_other_orgs_customer(client, two_orgs):
    a, b = two_orgs
    r = client.post("/invoices", json={"customer_id": b["customer"], "number": "X-1",
                                       "issue_date": "2026-11-01", "due_date": "2026-11-30",
                                       "amount_paise": 100}, headers=a["h"])
    assert r.status_code == 422


def test_org_id_in_body_is_ignored(client, two_orgs):
    a, b = two_orgs
    r = client.post("/customers", json={"name": "Sneaky", "org_id": b["org"]}, headers=a["h"])
    assert r.status_code == 201
    names_b = [x["name"] for x in client.get("/customers", headers=b["h"]).json()["items"]]
    assert "Sneaky" not in names_b


def test_x_org_id_of_foreign_org_is_403(client, two_orgs):
    a, b = two_orgs
    h = auth("owner-a@example.com", b["org"])
    assert client.get("/customers", headers=h).status_code == 403
    assert client.get("/customers", headers=auth("owner-a@example.com", "not-a-uuid")).status_code == 403


def test_audit_log_is_per_org(client, two_orgs):
    a, b = two_orgs
    logs = client.get("/audit-logs", headers=a["h"]).json()["items"]
    assert logs and {x["entity_id"] for x in logs}.isdisjoint({b["org"], b["customer"], b["invoice"]})


# ------------------------------------------------------------------- raw SQL as app_user
def _ctx(conn, org_id=None, user_id=None):
    conn.execute(text("SELECT set_config('app.current_org_id', :o, true),"
                      " set_config('app.current_user_id', :u, true)"),
                 {"o": org_id or "", "u": user_id or ""})


def test_app_user_is_not_privileged(app_engine):
    with app_engine.connect() as c:
        row = c.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
        assert row == (False, False)
        owners = c.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='public' "
                                "AND tableowner = current_user")).scalar()
        assert owners == 0


def test_raw_sql_without_context_sees_nothing(app_engine, two_orgs):
    with app_engine.begin() as c:
        for t in ALL_TENANT_TABLES:
            assert c.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0, t


def test_raw_sql_org_a_context_sees_only_a(app_engine, two_orgs):
    a, b = two_orgs
    with app_engine.begin() as c:
        _ctx(c, a["org"])
        for t in ALL_TENANT_TABLES:
            col = "id" if t == "organizations" else "org_id"
            others = c.execute(text(f"SELECT count(*) FROM {t} WHERE {col} <> :a"), {"a": a["org"]}).scalar()
            assert others == 0, t
        assert c.execute(text("SELECT count(*) FROM customers")).scalar() == 1
        assert c.execute(text("SELECT count(*) FROM invoices WHERE id = :i"), {"i": b["invoice"]}).scalar() == 0


def test_raw_sql_cannot_modify_other_org(app_engine, two_orgs):
    a, b = two_orgs
    with app_engine.begin() as c:
        _ctx(c, a["org"])
        assert c.execute(text("UPDATE invoices SET amount_paid_paise = amount_paise WHERE id = :i"),
                         {"i": b["invoice"]}).rowcount == 0
        assert c.execute(text("UPDATE customers SET name='x' WHERE id = :i"), {"i": b["customer"]}).rowcount == 0
        assert c.execute(text("DELETE FROM interactions WHERE id = :i"), {"i": b["interaction"]}).rowcount == 0
        assert c.execute(text("DELETE FROM customers WHERE org_id = :o"), {"o": b["org"]}).rowcount == 0


def test_raw_sql_cannot_move_row_to_other_org(app_engine, two_orgs):
    a, b = two_orgs
    with pytest.raises(ProgrammingError, match="row-level security"):
        with app_engine.begin() as c:
            _ctx(c, a["org"])
            c.execute(text("UPDATE customers SET org_id = :b WHERE id = :i"), {"b": b["org"], "i": a["customer"]})


def test_raw_sql_cannot_insert_into_other_org(app_engine, two_orgs):
    a, b = two_orgs
    with pytest.raises(ProgrammingError, match="row-level security"):
        with app_engine.begin() as c:
            _ctx(c, a["org"])
            c.execute(text("INSERT INTO customers (id, org_id, name) VALUES (gen_random_uuid(), :b, 'x')"),
                      {"b": b["org"]})


def test_audit_log_is_append_only(app_engine, two_orgs):
    a, _ = two_orgs
    for stmt in ("UPDATE audit_logs SET action='x'", "DELETE FROM audit_logs"):
        with pytest.raises(ProgrammingError, match="permission denied"):
            with app_engine.begin() as c:
                _ctx(c, a["org"])
                c.execute(text(stmt))


def test_cannot_disable_rls_as_app_user(app_engine):
    with pytest.raises(DBAPIError), app_engine.begin() as c:
        c.execute(text("ALTER TABLE invoices DISABLE ROW LEVEL SECURITY"))


def test_webhook_resolver_returns_only_org_id(app_engine, two_orgs):
    a, b = two_orgs
    with app_engine.begin() as c:  # no context, like an incoming webhook
        assert str(c.execute(text("SELECT resolve_org_by_invoice(:i)"), {"i": b["invoice"]}).scalar()) == b["org"]
        assert c.execute(text("SELECT resolve_org_by_invoice(gen_random_uuid())")).scalar() is None


# ------------------------------------------------------------------- Celery
def test_celery_task_requires_org_id(two_orgs):
    with pytest.raises(MissingOrgId):
        count_customers()
    with pytest.raises(MissingOrgId):
        count_customers(org_id=None)


def test_celery_task_sees_only_its_org(client, two_orgs):
    a, b = two_orgs
    client.post("/customers", json={"name": "Second"}, headers=b["h"])
    assert count_customers(org_id=a["org"]) == 1
    assert count_customers(org_id=b["org"]) == 2


def test_redis_and_storage_keys_namespaced():
    from app.worker import redis_key, storage_path

    assert redis_key("o1", "ratelimit", "wa") == "org:o1:ratelimit:wa"
    assert storage_path("o1", "imports", "f.xlsx") == "orgs/o1/imports/f.xlsx"


def test_resolver_role_cannot_read_amounts(owner_engine, two_orgs):
    with pytest.raises(ProgrammingError, match="permission denied"), owner_engine.begin() as c:
        c.execute(text("SET LOCAL ROLE app_resolver"))
        c.execute(text("SELECT amount_paise FROM invoices"))
