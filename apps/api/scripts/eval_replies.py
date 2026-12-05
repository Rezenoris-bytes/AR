"""Live evaluation of the reply classifier on 20 Hindi / English / Hinglish samples.

Run:  ANTHROPIC_API_KEY=... uv run python -m scripts.eval_replies
Pass bar (CLAUDE.md): >= 90% intent accuracy, promise dates exact.
"""
import sys
from datetime import date

from app.services.ai import ClaudeClassifier, ReplyContext

TODAY = date(2026, 12, 7)  # Monday
SAMPLES = [
    # (message, expected intent, expected promised_date or None)
    ("I will pay on 15th December", "promise", "2026-12-15"),
    ("Payment will be done by Friday", "promise", "2026-12-11"),
    ("kal tak payment kar dunga", "promise", "2026-12-08"),
    ("Sir 2 din mein bhej denge", "promise", "2026-12-09"),
    ("मैं 20 तारीख तक भुगतान कर दूंगा", "promise", "2026-12-20"),
    ("next monday ko pakka transfer kar denge", "promise", "2026-12-14"),
    ("Already paid yesterday, UTR 4521889", "paid_claim", None),
    ("payment kar diya hai bhai, check karo", "paid_claim", None),
    ("भुगतान हो चुका है, कृपया जांच लें", "paid_claim", None),
    ("Cheque deposited on 3rd, please check", "paid_claim", None),
    ("Rate is wrong, we agreed 450 per box not 520", "dispute", None),
    ("5 carton damage aaye the, pura payment nahi karenge", "dispute", None),
    ("यह बिल गलत है, माल वापस कर दिया था", "dispute", None),
    ("GST galat lagaya hai, revised invoice bhejo", "dispute", None),
    ("Please send me a copy of the invoice", "question", None),
    ("bank details bhej do", "question", None),
    ("कितना बकाया है?", "question", None),
    ("ok noted", "other", None),
    ("Will pay soon", "other", None),
    ("Good morning sir", "other", None),
]


def main() -> int:
    clf = ClaudeClassifier()
    ok = 0
    for msg, want, want_date in SAMPLES:
        r = clf.classify(ReplyContext(message=msg, today=TODAY, invoice_number="INV-1042",
                                      outstanding="₹1,18,000.00", due_date=date(2026, 11, 20)))
        good = r.intent == want and (want_date is None or r.promised_date == want_date)
        ok += good
        print(f"{'PASS' if good else 'FAIL'}  {want:10} got {r.intent:10} {r.promised_date or '':10} "
              f"conf={r.confidence:.2f}  {msg}")
    acc = ok / len(SAMPLES)
    print(f"\naccuracy {ok}/{len(SAMPLES)} = {acc:.0%}")
    return 0 if acc >= 0.9 else 1


if __name__ == "__main__":
    sys.exit(main())
