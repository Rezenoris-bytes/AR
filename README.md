# Collect: AI receivables agent for Indian SMEs

Collects B2B receivables over WhatsApp: scheduled reminders, AI reply handling (promises, disputes, "already paid", questions), a human inbox, payments, dashboard. Data comes from Zoho Books or Excel/CSV (Tally, Busy, Zoho exports, your own tracker). Reminder rules, message templates, custom fields, saved views, ageing buckets, send window and AI behaviour are all set per organisation in Settings. Multi-tenant with Postgres Row-Level Security.

Not built yet: Razorpay payment links (put your own UPI/payment link on an invoice or in the import instead), voice, Tally sync.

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
uv run celery -A app.worker.celery_app beat -l info     # separate terminal: reminders every 15 min
uv run python -m scripts.seed_demo you@example.com       # optional demo org (log in with that email)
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
- `AUTH_JWT_SECRET`: signs login tokens for the built-in email + password login (32+ chars). `ALLOW_SIGNUP=false` closes sign-ups. `AUTH_DEV_MODE=true` enables password-less local login (never in production). Supabase (`SUPABASE_URL`) is optional/legacy.
- `SECRETS_ENCRYPTION_KEY`: Fernet key for per-tenant credentials.
- `WHATSAPP_APP_SECRET` / `WHATSAPP_VERIFY_TOKEN`: webhook signature + Meta verification.
- `ANTHROPIC_API_KEY`: AI reply classification (optional; without it replies go to the inbox).

With `ENV=production` the API refuses to start if dev login is on, the encryption key is missing or the
public dev key, the database URL is not `app_user`, the WhatsApp webhook secrets are missing, or CORS allows localhost.

## Reminders and WhatsApp
1. Settings → Reminders: mode **Off** (default) → **Dry run** (records what would be sent, sends nothing) → **Live**.
   Rules are offsets from the due date (default −3, 0, +3, +7, +15, +30), each with a template. Send window
   10:00–19:00 in the org's time zone, Sundays skipped (both editable). Only customers with WhatsApp opt-in get messages.
2. Settings → Templates: edit text per language (`{{customer_name}}`, `{{amount}}`, `{{payment_link}}`, …).
   For live sending the same template name + language must be approved in Meta as a **Utility** template, with
   parameters in the order shown in the app.
3. Settings → WhatsApp: paste the phone number ID and a permanent access token (System User) from Meta; the app checks them.
4. In the Meta app → WhatsApp → Configuration: callback URL `https://<api>/webhooks/whatsapp`, verify token =
   `WHATSAPP_VERIFY_TOKEN`, subscribe to `messages`.
5. Replies: classified as promise / dispute / paid claim / question. Confidence below the threshold (default 0.7),
   paid claims and disputes land in **Inbox** for a person. Free-form replies are allowed only within 24h of the
   customer's last message (WhatsApp rule).

AI accuracy check (20 Hindi/English/Hinglish samples, needs `ANTHROPIC_API_KEY`): `cd apps/api && uv run python -m scripts.eval_replies`

## Deploy (India)
**AWS (Mumbai):** step-by-step guide in [`docs/deploy-aws.md`](docs/deploy-aws.md): free-tier pilot on one
t3.small with Postgres on the server (fits the new-account credits), or EC2 + RDS (~₹5,000/month).

Other option:
- **Database: Supabase, region Mumbai (ap-south-1).** SQL editor → run `infra/postgres/supabase.sql` with your own
  passwords. Connection strings: *Session pooler* (port 5432), user `app_user.<project-ref>` / `app_owner.<project-ref>`.
  Auth → enable email login; copy the project URL and anon key.
- **API + worker + beat: an India VPS** (Mumbai/Hyderabad) with Docker:
  ```bash
  cp deploy.env.example deploy.env && chmod 600 deploy.env   # fill it in
  docker compose -f docker-compose.prod.yml --env-file deploy.env up -d --build
  curl https://api.example.in/health                          # {"status":"ok","database":"ok","redis":"ok"}
  ```
  Caddy gets the TLS certificate. Run exactly one `beat`. Logs are JSON lines with `request_id` and `org_id`
  (`docker compose logs api | jq 'select(.org_id=="…")'`). Errors go to Sentry if `SENTRY_DSN` is set (no request
  bodies, stack locals or user info are sent).
- **Web: Vercel.** Root directory `apps/web`; env `NEXT_PUBLIC_API_URL=https://api.example.in`,
  `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`. Put the Vercel domain in the API's `CORS_ORIGINS`.
- Update the Zoho redirect URI to `https://<api>/integrations/zoho/callback` in the Zoho console.
- Backups: Supabase daily backups (enable PITR on a paid plan); back up `SECRETS_ENCRYPTION_KEY` separately.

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
