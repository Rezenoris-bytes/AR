import re

_DIGITS = re.compile(r"\D")


def normalize_phone_in(raw: str | None) -> str | None:
    """Normalise to E.164, defaulting to India (+91). Raises ValueError if invalid."""
    if raw is None or str(raw).strip() == "":
        return None
    s = str(raw).strip()
    s = s.removesuffix(".0")  # Excel numeric cells
    plus = s.startswith("+")
    d = _DIGITS.sub("", s)
    if plus:
        if not 8 <= len(d) <= 15:
            raise ValueError(f"invalid phone: {raw!r}")
        if d.startswith("91") and not re.fullmatch(r"91[6-9]\d{9}", d):
            raise ValueError(f"invalid Indian mobile: {raw!r}")
        return "+" + d
    if d.startswith("0") and len(d) == 11:
        d = d[1:]
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    if re.fullmatch(r"[6-9]\d{9}", d):
        return "+91" + d
    raise ValueError(f"invalid Indian mobile: {raw!r}")
