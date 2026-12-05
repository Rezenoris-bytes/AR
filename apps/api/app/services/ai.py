"""Customer-reply classification with Claude (structured output, validated by Pydantic).

The classifier is an interface so tests and the offline eval can swap it; production uses
Claude Haiku. Without ANTHROPIC_API_KEY ``get_classifier()`` returns None and every reply goes
to the human inbox.
"""
from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol

import anthropic
from pydantic import BaseModel, Field

from app.config import get_settings

SYSTEM = """You classify WhatsApp replies that business customers in India send to a supplier's \
payment reminder. Replies may be in English, Hindi (Devanagari), Hinglish (Hindi in Latin script), \
or a mix, and are often short and informal.

Pick exactly one intent:
- promise: the customer commits to paying on or by a date, or within a period ("kal tak", \
"next Monday", "by 15th", "2 din mein"). Convert relative dates to an absolute date using today's date.
- dispute: the customer says the invoice is wrong or should not be paid as billed (wrong amount, \
goods damaged/short/returned, rate difference, not ordered, GST issue).
- paid_claim: the customer says they have already paid or sent the money (possibly with a UTR or \
cheque number).
- question: the customer asks for information (copy of invoice, bank details, amount, due date, \
how to pay) without promising, disputing or claiming payment.
- other: anything else (greetings, "ok", "noted", requests to call, unclear text).

If a reply both promises and asks something, prefer promise. "Will pay soon" with no date or period \
is other, not promise.

confidence is your probability (0 to 1) that the intent is right. Use below 0.7 when the message is \
ambiguous. promised_date is ISO yyyy-mm-dd, only for promise. promised_amount is the rupee amount \
the customer says they will pay as digits (e.g. "25000"), only if stated. reason is a short English \
summary for the collections team."""


class ReplyClassification(BaseModel):
    intent: Literal["promise", "dispute", "paid_claim", "question", "other"]
    confidence: float
    promised_date: str | None = Field(default=None, description="yyyy-mm-dd, promise only")
    promised_amount: str | None = Field(default=None, description="rupees as digits, if stated")
    language: Literal["en", "hi", "hinglish", "other"]
    reason: str


@dataclass
class ReplyContext:
    message: str
    today: date
    invoice_number: str | None = None
    outstanding: str | None = None  # formatted ₹
    due_date: date | None = None


class Classifier(Protocol):
    def classify(self, ctx: ReplyContext) -> ReplyClassification: ...


class AIUnavailable(Exception):
    """Transient: network / overload. The Celery task retries."""


def user_prompt(ctx: ReplyContext) -> str:
    lines = [f"Today: {ctx.today.isoformat()} ({ctx.today:%A})"]
    if ctx.invoice_number:
        lines.append(f"Invoice: {ctx.invoice_number}, outstanding {ctx.outstanding}, due {ctx.due_date}")
    lines.append(f"Customer reply:\n<reply>\n{ctx.message}\n</reply>")
    return "\n".join(lines)


class ClaudeClassifier:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        s = get_settings()
        self.client = anthropic.Anthropic(api_key=api_key or s.anthropic_api_key, max_retries=3, timeout=30.0)
        self.model = model or s.ai_model

    def classify(self, ctx: ReplyContext) -> ReplyClassification:
        try:
            resp = self.client.messages.parse(
                model=self.model,
                max_tokens=2048,
                system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user_prompt(ctx)}],
                output_config={"effort": "low"},
                output_format=ReplyClassification,
            )
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as e:
            raise AIUnavailable(str(e)) from e
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            return ReplyClassification(intent="other", confidence=0.0, language="other",
                                       reason=f"model did not classify ({resp.stop_reason})")
        out = resp.parsed_output
        out.confidence = min(max(out.confidence, 0.0), 1.0)
        return out


def get_classifier() -> Classifier | None:
    return ClaudeClassifier() if get_settings().anthropic_api_key else None
