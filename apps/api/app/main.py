import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import logs
from app.config import get_settings
from app.db import new_session
from app.routers import (
    activity,
    auth,
    collections,
    customers,
    customise,
    dashboard,
    followups,
    imports,
    integrations,
    invoices,
    notes,
    orgs,
    reminders,
    team,
    webhooks,
)
from app.routers import settings as settings_router

settings = get_settings()
logs.setup("WARNING" if settings.env == "test" else "INFO")
logger = logging.getLogger("collect.api")
logs.init_sentry(settings, "api")

app = FastAPI(title="Collect API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (
    auth.router,
    team.router,
    orgs.router,
    customers.router,
    invoices.router,
    activity.router,
    imports.router,
    integrations.router,
    settings_router.router,
    customise.router,
    notes.router,
    reminders.router,
    webhooks.router,
    collections.router,
    dashboard.router,
    followups.router,
):
    app.include_router(r)


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid = request.headers.get("X-Request-Id", "")
    if not (0 < len(rid) <= 64 and rid.replace("-", "").replace("_", "").isalnum()):
        rid = uuid.uuid4().hex[:16]
    logs.new_context(request_id=rid)
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("unhandled error", extra={"extra_fields": {"path": request.url.path}})
        raise
    ms = round((time.perf_counter() - t0) * 1000, 1)
    logs.log(
        logger,
        logging.INFO,
        "request",
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        ms=ms,
    )
    response.headers["X-Request-Id"] = rid
    return response


@app.get("/health", tags=["ops"])
def health() -> JSONResponse:
    """Liveness + dependencies: database (as app_user) and Redis (Celery broker)."""
    checks = {}
    try:
        with new_session() as s:
            s.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["database"] = f"error: {type(e).__name__}"
    try:
        import redis

        r = redis.Redis.from_url(settings.redis_url, socket_timeout=2)
        try:
            r.ping()
        finally:
            r.close()
        checks["redis"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["redis"] = f"error: {type(e).__name__}"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", **checks}, status_code=200 if ok else 503)
