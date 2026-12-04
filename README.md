# Collect: AI receivables agent for Indian SMEs

Collects B2B receivables over WhatsApp + UPI: reminders, AI reply handling (promises, disputes, "already paid"), auto-reconciliation via Razorpay, dashboard. Multi-tenant with Postgres Row-Level Security.

```
apps/api   FastAPI + SQLAlchemy + Alembic + Celery   (Python 3.12, uv)
apps/web   Next.js + Tailwind + shadcn/ui + TanStack Query
infra/     Postgres role setup
docs/      market analysis, screenshots
```

## Run with Docker
```bash
docker compose up --build
```
Web: http://localhost:3000 (dev login: any email) · API docs: http://localhost:8000/docs

## Run without Docker
Needs Postgres 16, Redis, uv, Node 22.
```bash
psql -U postgres -f infra/postgres/init.sql          # roles app_owner / app_user / app_resolver + db "collect"
cd apps/api && cp .env.example .env && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
uv run celery -A app.worker.celery_app worker -l info   # separate terminal
cd apps/web && cp .env.example .env.local && npm install && npm run dev
```

## Tests
```bash
psql -U postgres -c "ALTER ROLE app_owner CREATEDB"   # once: tests create collect_test
cd apps/api && uv run pytest
```
`tests/test_isolation.py` (tenant isolation through API, raw SQL as `app_user`, Celery) and `tests/test_money.py` must always pass.

## Environment variables
See `apps/api/.env.example` and `apps/web/.env.example`. Key ones:
- `DATABASE_URL`: **app_user** (RLS enforced). `MIGRATION_DATABASE_URL`: **app_owner**.
- `SUPABASE_URL` / `SUPABASE_JWT_SECRET`: JWT verification. `AUTH_DEV_MODE=true` enables local login (never in production).
- `SECRETS_ENCRYPTION_KEY`: Fernet key for per-tenant credentials.

## Importing data
- **Excel / CSV:** Import → Excel/CSV. Works with Tally/Busy "Bills Receivable" / "Outstanding" reports, Zoho exports or your own sheet. Columns are auto-matched; bad rows are skipped and downloadable as CSV.
  Sample file: `cd apps/api && uv run python scripts/sample_import.py 5000 sample.xlsx`
- **Zoho Books:**
  1. https://api-console.zoho.in → *Add Client* → *Server-based Applications*.
     Redirect URI: `http://localhost:8000/integrations/zoho/callback` (your API URL in production).
  2. Put the Client ID/Secret in `ZOHO_CLIENT_ID` / `ZOHO_CLIENT_SECRET` and restart the API.
  3. In the app: Import → Zoho Books → *Connect Zoho Books* → *Sync now*. Access is read-only.
  4. Live test: set `ZOHO_LIVE_CLIENT_ID`, `ZOHO_LIVE_CLIENT_SECRET`, `ZOHO_LIVE_REFRESH_TOKEN`, `ZOHO_LIVE_ORG_ID` and run `uv run pytest tests/test_zoho.py`.

## How tenancy works
1. Request → JWT verified → user → membership (optionally chosen via `X-Org-Id`, which must be one of the user's orgs).
2. `set_config('app.current_org_id', …, true)` at the start of every transaction.
3. Postgres RLS (`ENABLE` + `FORCE`) filters every tenant table; the API role cannot bypass it.
4. Celery tasks use `@tenant_task()` and must be called with `org_id=`.

Adding a tenant table: add `org_id`, add it to the RLS migration list + grant, add an isolation test.
