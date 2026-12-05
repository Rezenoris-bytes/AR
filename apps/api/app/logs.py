"""Structured JSON logs. Every line carries request_id / org_id / user_id when known."""

import contextvars
import json
import logging
import sys
import time

# One mutable dict per request/task. Sync dependencies run in a threadpool with a *copy* of the context,
# so rebinding a ContextVar there is invisible to the middleware; mutating a shared dict is not.
_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("log_ctx", default=None)


def new_context(**fields) -> dict:
    d = {k: v for k, v in fields.items() if v is not None}
    _ctx.set(d)
    return d


def _get() -> dict:
    d = _ctx.get()
    if d is None:
        d = new_context()
    return d


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
            **(_ctx.get() or {}),
        }
        out.update(getattr(record, "extra_fields", {}) or {})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps({k: v for k, v in out.items() if v is not None}, default=str)


def setup(level: str = "INFO") -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)
    for noisy in ("uvicorn.access", "httpx", "httpx2", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def set_org(org: object | None, user: object | None = None) -> None:
    d = _get()
    if org:
        d["org_id"] = str(org)
    else:
        d.pop("org_id", None)
    if user:
        d["user_id"] = str(user)
    try:
        import sentry_sdk

        if org:
            sentry_sdk.set_tag("org_id", str(org))
    except ImportError:
        pass


def log(logger: logging.Logger, level: int, msg: str, **fields) -> None:
    logger.log(level, msg, extra={"extra_fields": fields})


def init_sentry(settings, component: str) -> None:
    """No DSN, no Sentry. PII off: phone numbers and message text must not leave India in error reports."""
    if not settings.sentry_dsn:
        return
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.env,
        server_name=component,
        traces_sample_rate=0.0,
        # Stack locals, request bodies and task arguments can hold customer phones and messages.
        data_collection={"user_info": False, "http_bodies": [], "stack_frame_variables": False,
                         "database_query_data": False, "queues": False},
    )
