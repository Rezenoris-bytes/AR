"""Money logic. All amounts are integer paise. No floats anywhere."""
from dataclasses import dataclass
from datetime import date

AGING_BUCKETS = ("current", "0_30", "31_60", "61_90", "90_plus")  # default bounds


def to_paise(value: str | int) -> int:
    """Parse a rupee amount exactly ("1,23,456.78", "₹ 999", 500) into paise.

    Raises ValueError for >2 decimals or invalid input. Never uses float.
    """
    if isinstance(value, bool):
        raise ValueError("invalid amount")
    if isinstance(value, int):
        return value * 100
    s = str(value).strip().replace("₹", "").replace("Rs.", "").replace("Rs", "")
    s = s.replace(",", "").replace(" ", "")
    neg = s.startswith("-")
    if neg or s.startswith("+"):
        s = s[1:]
    if not s or s.count(".") > 1:
        raise ValueError(f"invalid amount: {value!r}")
    whole, _, frac = s.partition(".")
    if not (whole or frac) or (whole and not whole.isdigit()) or (frac and not frac.isdigit()):
        raise ValueError(f"invalid amount: {value!r}")
    if len(frac) > 2:
        if set(frac[2:]) != {"0"}:
            raise ValueError(f"more than 2 decimals: {value!r}")
        frac = frac[:2]
    paise = int(whole or "0") * 100 + int((frac + "00")[:2])
    return -paise if neg else paise


def format_inr(paise: int) -> str:
    """Display only. Indian digit grouping: ₹1,23,456.78."""
    sign = "-" if paise < 0 else ""
    rupees, p = divmod(abs(paise), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return f"{sign}₹{s}.{p:02d}"


@dataclass(frozen=True)
class PaymentResult:
    amount_paid_paise: int
    status: str
    applied_paise: int
    excess_paise: int  # overpayment; recorded, never silently dropped


def apply_payment(amount_paise: int, already_paid: int, payment_paise: int, status: str) -> PaymentResult:
    if payment_paise <= 0:
        raise ValueError("payment must be positive")
    outstanding = max(amount_paise - already_paid, 0)
    applied = min(payment_paise, outstanding)
    excess = payment_paise - applied
    new_paid = already_paid + applied
    return PaymentResult(new_paid, status_for(amount_paise, new_paid, status), applied, excess)


def status_for(amount_paise: int, paid_paise: int, current: str = "pending") -> str:
    if current == "written_off":
        return current
    if paid_paise >= amount_paise:
        return "paid"
    if current == "disputed":
        return current
    return "partially_paid" if paid_paise > 0 else "pending"


def outstanding(amount_paise: int, paid_paise: int) -> int:
    return max(amount_paise - paid_paise, 0)


DEFAULT_BOUNDS = (30, 60, 90)


def bucket_labels(bounds=DEFAULT_BOUNDS) -> tuple[str, ...]:
    """[30, 60, 90] -> current, 0_30, 31_60, 61_90, 90_plus (configurable per org)."""
    b = list(bounds)
    mids = [f"{(b[i - 1] + 1) if i else 0}_{b[i]}" for i in range(len(b))]
    return ("current", *mids, f"{b[-1]}_plus")


def aging_bucket(due: date, today: date, bounds=DEFAULT_BOUNDS) -> str:
    days = (today - due).days
    labels = bucket_labels(bounds)
    if days <= 0:
        return labels[0]
    for i, b in enumerate(bounds):
        if days <= b:
            return labels[i + 1]
    return labels[-1]


def aging(invoices: list[tuple[date, int, int]], today: date, bounds=DEFAULT_BOUNDS) -> dict[str, int]:
    """invoices: (due_date, amount_paise, paid_paise). Buckets sum to total outstanding."""
    out = dict.fromkeys(bucket_labels(bounds), 0)
    for due, amt, paid in invoices:
        out[aging_bucket(due, today, bounds)] += outstanding(amt, paid)
    return out
