import json
import logging

from app import logs


def test_json_log_line_carries_org_and_request():
    logs.new_context(request_id="r1")
    logs.set_org("org-a", "user-1")
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "hello %s", ("x",), None)
    rec.extra_fields = {"path": "/invoices"}
    line = json.loads(logs.JsonFormatter().format(rec))
    assert line["msg"] == "hello x" and line["request_id"] == "r1"
    assert line["org_id"] == "org-a" and line["user_id"] == "user-1" and line["path"] == "/invoices"
    logs.set_org(None)
    assert "org_id" not in json.loads(logs.JsonFormatter().format(rec))


def test_request_id_header_is_echoed(client):
    r = client.get("/health", headers={"X-Request-Id": "abc123"})
    assert r.headers["X-Request-Id"] == "abc123"


def test_untrusted_request_id_is_replaced(client):
    r = client.get("/health", headers={"X-Request-Id": "x" * 500})
    assert len(r.headers["X-Request-Id"]) == 16
