from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_settings
from app.db import new_session
from app.routers import (
    activity,
    auth,
    collections,
    customers,
    customise,
    dashboard,
    imports,
    integrations,
    invoices,
    notes,
    orgs,
    reminders,
    webhooks,
)
from app.routers import settings as settings_router

settings = get_settings()
if settings.sentry_dsn:
    import sentry_sdk

    sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.env)

app = FastAPI(title="Collect API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth.router, orgs.router, customers.router, invoices.router, activity.router, imports.router,
          integrations.router, settings_router.router, customise.router, notes.router,
          reminders.router, webhooks.router, collections.router, dashboard.router):
    app.include_router(r)


@app.get("/health", tags=["ops"])
def health() -> dict:
    with new_session() as s:
        s.execute(text("SELECT 1"))
    return {"status": "ok"}
