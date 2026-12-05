from datetime import date, timedelta

import pytest

from app.money import (
    aging,
    aging_bucket,
    apply_payment,
    format_inr,
    outstanding,
    status_for,
    to_paise,
)


@pytest.mark.parametrize("raw,expected", [
    ("1,23,456.78", 12345678), ("₹ 999", 99900), ("Rs. 10.5", 1050), (500, 50000),
    ("0.01", 1), ("1180.00", 118000), ("100.990", 10099), ("-25.50", -2550), (".5", 50),
])
def test_to_paise_exact(raw, expected):
    assert to_paise(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "1.2.3", "10.555", "1,0a", True])
def test_to_paise_rejects(raw):
    with pytest.raises(ValueError):
        to_paise(raw)


def test_tally_round_off_kept_exactly():
    # 1000 + 18% GST = 1180; Tally total with round-off e.g. 1179.66 -> 1180.00 shown on invoice.
    assert to_paise("1180.00") == 118000  # we import what the source shows, no recalculation


@pytest.mark.parametrize("paise,shown", [
    (0, "₹0.00"), (1, "₹0.01"), (99, "₹0.99"), (100000, "₹1,000.00"),
    (12345678, "₹1,23,456.78"), (1000000000, "₹1,00,00,000.00"), (-2550, "-₹25.50"),
])
def test_format_inr(paise, shown):
    assert format_inr(paise) == shown


def test_partial_payments_then_full():
    r1 = apply_payment(100000, 0, 30000, "pending")
    assert (r1.amount_paid_paise, r1.status, r1.excess_paise) == (30000, "partially_paid", 0)
    r2 = apply_payment(100000, r1.amount_paid_paise, 70000, r1.status)
    assert (r2.amount_paid_paise, r2.status) == (100000, "paid")


def test_overpayment_records_excess():
    r = apply_payment(100000, 90000, 25000, "partially_paid")
    assert r.amount_paid_paise == 100000 and r.applied_paise == 10000 and r.excess_paise == 15000
    assert r.status == "paid"


def test_payment_on_paid_invoice_is_all_excess():
    r = apply_payment(100000, 100000, 500, "paid")
    assert r.applied_paise == 0 and r.excess_paise == 500


def test_payment_must_be_positive():
    with pytest.raises(ValueError):
        apply_payment(100, 0, 0, "pending")


def test_status_rules():
    assert status_for(100, 0) == "pending"
    assert status_for(100, 50, "disputed") == "disputed"
    assert status_for(100, 100, "disputed") == "paid"
    assert status_for(100, 100, "written_off") == "written_off"
    assert outstanding(100, 150) == 0


def test_aging_buckets_boundaries():
    t = date(2026, 12, 4)
    assert aging_bucket(t, t) == "current"
    assert aging_bucket(t - timedelta(1), t) == "0_30"
    assert aging_bucket(t - timedelta(30), t) == "0_30"
    assert aging_bucket(t - timedelta(31), t) == "31_60"
    assert aging_bucket(t - timedelta(90), t) == "61_90"
    assert aging_bucket(t - timedelta(91), t) == "90_plus"


def test_aging_sums_to_total_outstanding():
    t = date(2026, 12, 4)
    invs = [(t + timedelta(5), 10000, 0), (t - timedelta(10), 55555, 5555),
            (t - timedelta(45), 99999, 99999), (t - timedelta(75), 123456, 0),
            (t - timedelta(400), 1, 0), (t - timedelta(3), 100, 250)]
    buckets = aging(invs, t)
    assert sum(buckets.values()) == sum(outstanding(a, p) for _, a, p in invs)
    assert buckets["31_60"] == 0


def test_custom_aging_buckets_sum_to_outstanding():
    from app.money import bucket_labels

    t = date(2026, 12, 5)
    bounds = [15, 45, 90, 180]
    assert bucket_labels(bounds) == ("current", "0_15", "16_45", "46_90", "91_180", "180_plus")
    assert aging_bucket(t - timedelta(16), t, bounds) == "16_45"
    assert aging_bucket(t - timedelta(181), t, bounds) == "180_plus"
    invs = [(t - timedelta(d), 100_00 * d + 7, 3 if d % 2 else 0) for d in range(-10, 400, 7)]
    out = aging(invs, t, bounds)
    assert sum(out.values()) == sum(max(a - p, 0) for _, a, p in invs)
