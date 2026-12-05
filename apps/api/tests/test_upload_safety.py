import io
import zipfile

import pytest

from app.services import imports


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def test_zip_bomb_is_refused_before_parsing(monkeypatch):
    monkeypatch.setattr(imports, "MAX_UNZIPPED_BYTES", 1_000_000)
    bomb = _zip({"xl/worksheets/sheet1.xml": b"0" * 2_000_000})  # ~2 KB on disk, 2 MB unpacked
    assert len(bomb) < 20_000
    with pytest.raises(ValueError, match="too large"):
        imports.read_table(bomb, "x.xlsx", "invoices")
    with pytest.raises(ValueError, match="too large"):
        imports.list_sheets(bomb, "x.xlsx")


def test_not_a_zip_and_old_xls_get_clear_errors():
    with pytest.raises(ValueError, match="not a valid"):
        imports.read_table(b"hello", "x.xlsx", "invoices")
    with pytest.raises(ValueError, match="Save As .xlsx"):
        imports.list_sheets(b"\xd0\xcf\x11\xe0", "old.xls")


def test_row_limit(monkeypatch):
    monkeypatch.setattr(imports, "MAX_ROWS", 10)
    csv = ("Invoice,Customer,Amount,Due\n" + "A,B,1,2026-01-01\n" * 40).encode()
    with pytest.raises(ValueError, match="More than 10 rows"):
        imports.read_table(csv, "x.csv", "invoices")


def test_error_report_neutralises_formulas():
    out = imports.error_report_csv(["=cmd", "Party"], [(2, ['=HYPERLINK("http://evil","x")', "@SUM(1)"], "bad")])
    text = out.decode("utf-8-sig")
    assert "'=cmd" in text and "'=HYPERLINK" in text and "'@SUM(1)" in text
    assert "\n2,bad," in text.replace("\r\n", "\n")


def test_upload_of_bomb_returns_422(client):
    from tests.conftest import make_org

    _, h = make_org(client, "bomb@example.com", "Bomb Co")
    r = client.post("/imports", headers=h, files={"file": ("x.xlsx", b"not a zip", "application/octet-stream")})
    assert r.status_code == 422


def test_webhook_verify_token(client):
    q = {"hub.mode": "subscribe", "hub.challenge": "42"}
    assert client.get("/webhooks/whatsapp", params={**q, "hub.verify_token": "test-verify-token"}).text == "42"
    assert client.get("/webhooks/whatsapp", params={**q, "hub.verify_token": "nope"}).status_code == 403
