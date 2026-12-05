"""Message templates: ``{{variable}}`` placeholders, rendered per invoice.

A line whose placeholders all render empty is dropped, so "Pay here: {{payment_link}}"
disappears when an invoice has no link instead of sending a dangling label.
"""
import re
from dataclasses import dataclass
from datetime import date

from app.money import format_inr, outstanding

VARIABLES = {
    "customer_name": "Customer name",
    "invoice_number": "Invoice number",
    "amount": "Outstanding amount (₹)",
    "invoice_total": "Invoice total (₹)",
    "due_date": "Due date (dd/mm/yyyy)",
    "days_overdue": "Days overdue",
    "business_name": "Your business name",
    "payment_link": "Payment link",
}
_VAR = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


def variables_in(body: str) -> list[str]:
    seen: list[str] = []
    for v in _VAR.findall(body):
        if v not in seen:
            seen.append(v)
    return seen


def unknown_variables(body: str) -> list[str]:
    return [v for v in variables_in(body) if v not in VARIABLES]


def render(body: str, ctx: dict[str, str]) -> str:
    lines = []
    for line in body.splitlines():
        names = _VAR.findall(line)
        if names and all(not ctx.get(n) for n in names):
            continue
        lines.append(_VAR.sub(lambda m: ctx.get(m.group(1), ""), line))
    return "\n".join(lines).strip()


@dataclass
class InvoiceContext:
    customer_name: str
    invoice_number: str
    amount_paise: int
    amount_paid_paise: int
    due_date: date
    business_name: str
    payment_link: str | None = None

    def as_dict(self, today: date) -> dict[str, str]:
        overdue = max((today - self.due_date).days, 0)
        return {
            "customer_name": self.customer_name,
            "invoice_number": self.invoice_number,
            "amount": format_inr(outstanding(self.amount_paise, self.amount_paid_paise)),
            "invoice_total": format_inr(self.amount_paise),
            "due_date": self.due_date.strftime("%d/%m/%Y"),
            "days_overdue": str(overdue),
            "business_name": self.business_name,
            "payment_link": self.payment_link or "",
        }


SAMPLE = InvoiceContext("Sharma Traders", "INV-1042", 11800000, 1800000, date(2026, 11, 20), "Your Business",
                        "https://example.com/pay/INV-1042")
