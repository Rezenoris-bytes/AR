"""Seed a demo organisation so the dashboard, inbox and timelines have something to show.

    uv run python -m scripts.seed_demo [owner-email]

Customers, invoices, payments, custom fields and views go through the real API (validation, RLS, audit).
Conversation history (reminders, replies, promises, disputes) is written directly, since producing it for
real needs WhatsApp and the AI classifier. Dev only: it uses dev tokens, so SUPABASE_JWT_SECRET must be set.
Running it again creates another demo org; nothing existing is touched.
"""

import random
import sys
from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient

from app.auth import mint_dev_token
from app.db import tenant_session
from app.main import app
from app.models import Dispute, Interaction, Invoice, Promise

PARTIES = [  # name, language, city, region, tags
    ("Sharma Traders", "hi", "Delhi", "North", ["Key account"]),
    ("Gupta & Sons", "en", "Delhi", "North", []),
    ("Mehta Agencies", "en", "Mumbai", "West", ["Key account", "Slow payer"]),
    ("Patel Distributors", "hi", "Ahmedabad", "West", ["Slow payer"]),
    ("Iyer Enterprises", "en", "Chennai", "South", []),
    ("Khan Wholesale", "hi", "Lucknow", "North", ["Slow payer"]),
    ("Reddy Steels", "en", "Hyderabad", "South", ["Key account"]),
    ("Singh Hardware", "hi", "Ludhiana", "North", []),
    ("Das Pharma", "en", "Kolkata", "East", ["Legal notice sent"]),
    ("Joshi Textiles", "hi", "Surat", "West", []),
    ("Nair Electricals", "en", "Kochi", "South", ["Slow payer"]),
    ("Kulkarni Auto Parts", "en", "Pune", "West", []),
]
OFFSETS = (-10, -3, 0, 2, 5, 9, 18, 26, 40, 55, 75, 110)  # days past due; negative = not yet due


def main(email: str = "demo@example.com") -> int:
    rnd = random.Random(11)  # noqa: S311 - demo data, not crypto
    today = date.today()
    c = TestClient(app)
    h = {"Authorization": f"Bearer {mint_dev_token(email)}"}

    def call(method: str, path: str, **kw):
        r = c.request(method, path, headers=h, **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path} -> {r.status_code}: {r.text}")
        return r.json()

    org = call("POST", "/orgs", json={"name": "Demo Distributors Pvt Ltd"})
    h["X-Org-Id"] = org["id"]
    call("PATCH", "/settings", json={"business_display_name": "Demo Distributors", "reminders_mode": "dry_run"})

    call("POST", "/custom-fields", json={"entity": "invoice", "label": "Salesperson", "type": "select",
                                         "options": ["Ravi", "Anita", "Imran"]})
    call("POST", "/custom-fields", json={"entity": "invoice", "label": "Follow-up remark", "type": "text"})
    call("POST", "/custom-fields", json={"entity": "customer", "label": "Region", "type": "select",
                                         "options": ["North", "South", "East", "West"]})
    call("POST", "/custom-fields", json={"entity": "customer", "label": "Tags", "type": "tags"})
    call("POST", "/custom-fields", json={"entity": "customer", "label": "City", "type": "text", "show_in_list": False})

    invoices: list[tuple[dict, dict]] = []
    n = 0
    for i, (name, lang, city, region, tags) in enumerate(PARTIES):
        cust = call("POST", "/customers", json={
            "name": name, "phone_e164": f"+9198{rnd.randint(10_000_000, 99_999_999)}", "language": lang,
            "whatsapp_opt_in": i % 5 != 4, "opt_in_source": "demo seed", "custom": {"city": city, "region": region, "tags": tags}})
        for k in range(rnd.randint(1, 3)):
            n += 1
            overdue = OFFSETS[(i + k * 5) % len(OFFSETS)]
            due = today - timedelta(days=overdue)
            amount = rnd.randint(8_000, 4_50_000) * 100 + rnd.choice((0, 0, 50))  # paise
            inv = call("POST", "/invoices", json={
                "customer_id": cust["id"], "number": f"DD/26-27/{n:04d}", "issue_date": str(due - timedelta(days=30)),
                "due_date": str(due), "amount_paise": amount,
                "custom": {"salesperson": rnd.choice(["Ravi", "Anita", "Imran"])}})
            invoices.append((cust, inv))
            if n % 4 == 0:  # some part payments
                call("POST", f"/invoices/{inv['id']}/payments",
                     json={"amount_paise": amount // 3, "reference": f"NEFT{n:06d}"})
    # a couple fully paid
    for j, (_, inv) in enumerate(invoices[1:3]):
        rest = inv["amount_paise"] - (call("GET", f"/invoices/{inv['id']}")["amount_paid_paise"])
        call("POST", f"/invoices/{inv['id']}/payments", json={"amount_paise": rest, "reference": f"UPI-DEMO-{j}"})

    call("POST", "/saved-views", json={"name": "South – overdue",
                                       "filters": {"overdue_only": True, "customer_custom": {"region": "South"}}})
    call("POST", "/saved-views", json={"name": "90+ days", "filters": {"open_only": True, "min_days_overdue": 90}})
    call("POST", "/saved-views", json={"name": "Ravi's accounts",
                                       "filters": {"open_only": True, "custom": {"salesperson": "Ravi"}}})
    call("POST", "/notes", json={"customer_id": invoices[0][0]["id"],
                                 "body": "Spoke to accounts; cheque expected after GST filing."})

    _conversations(org["id"], invoices, today)
    print(f"Demo org {org['id']} created for {email}: {len(PARTIES)} customers, {len(invoices)} invoices.")
    return 0


def _conversations(org_id: str, invoices: list[tuple[dict, dict]], today: date) -> None:
    now = datetime.now(UTC)
    replies = [
        ("promise", 0.93, "Payment kar denge 15 tareekh tak", False),
        ("dispute", 0.88, "Rate galat lagaya hai, 2 cartons short aaye the", False),
        ("paid_claim", 0.91, "Already paid yesterday via NEFT, please check", True),
        ("question", 0.55, "Can you send the invoice copy again?", True),
        ("other", 0.40, "Call me tomorrow", True),
    ]
    with tenant_session(org_id) as db:
        for idx, (cust, inv) in enumerate(invoices):
            if inv["due_date"] > str(today):
                continue
            db.add(Interaction(org_id=org_id, customer_id=cust["id"], invoice_id=inv["id"], channel="whatsapp",
                               direction="out", template_name="payment_reminder_overdue", status="dry_run",
                               dedupe_key=f"{inv['id']}:3:demo", created_at=now - timedelta(days=2, hours=idx)))
        for (cust, inv), (intent, conf, text, human) in zip(invoices[4:], replies, strict=False):
            it = Interaction(org_id=org_id, customer_id=cust["id"], invoice_id=inv["id"], channel="whatsapp",
                             direction="in", content=text, status="received", intent=intent,
                             intent_confidence=conf, needs_human=human, created_at=now - timedelta(hours=3))
            db.add(it)
            db.flush()
            if intent == "promise":
                db.add(Promise(org_id=org_id, invoice_id=inv["id"], interaction_id=it.id,
                               promised_date=today + timedelta(days=5)))
            elif intent == "dispute":
                db.add(Dispute(org_id=org_id, invoice_id=inv["id"], interaction_id=it.id, reason=text))
                db.get(Invoice, inv["id"]).status = "disputed"


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
