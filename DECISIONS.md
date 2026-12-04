# Decisions

| # | Date | Decision | Why |
|---|---|---|---|
| 1 | 2026-12-04 | Project lives in `collect-agent/` (monorepo root) | The working dir was not a repo; kept the home folder clean |
| 2 | 2026-12-04 | Added a missed-promise check and a first-class human inbox to the MVP | Market analysis gaps #2 and #5; both small |
| 3 | 2026-12-04 | **Zoho Books + Excel/CSV are the primary data sources**; Tally/Busy later | Owner's direction. Zoho sync planned in Phase 3 (OAuth, India DC `accounts.zoho.in`, upsert on `source='zoho'` + `external_id`) |
| 4 | 2026-12-04 | Supabase Auth in prod; **dev-token login** (`AUTH_DEV_MODE`) locally | Run and test without a Supabase project. Endpoint 404s when `ENV=production` (tested) |
| 5 | 2026-12-04 | JWT verified by HS256 secret *or* Supabase JWKS (ES256/RS256) | Supabase supports both; JWKS recommended for new projects |
| 6 | 2026-12-04 | `X-Org-Id` header picks the active org **only among the user's memberships**; otherwise 403 | Needed for the org switcher (accountants manage many orgs); org is never taken from body/URL |
| 7 | 2026-12-04 | Tenant context re-applied on every transaction (SQLAlchemy `after_begin`) | A mid-request commit or a Celery task can never lose `app.current_org_id` |
| 8 | 2026-12-04 | Webhook org lookup through `SECURITY DEFINER` functions owned by NOLOGIN `app_resolver` with column-level grants (id/org_id only) | FORCE RLS blocks even the owner; this keeps the bypass as narrow as possible |
| 9 | 2026-12-04 | Sync SQLAlchemy + psycopg 3 (not async) | Same code path for FastAPI threadpool and Celery; simpler |
| 10 | 2026-12-04 | Enums as `VARCHAR` + `CHECK` constraints, not Postgres enums | Easier migrations when adding values (e.g. new channels) |
| 11 | 2026-12-04 | `org_integrations` table added now (Zoho/WhatsApp/Razorpay; encrypted credentials; `external_account_id` for webhook mapping) | Needed for Zoho in Phase 3; schema stays stable |
| 12 | 2026-12-04 | Extra column `interactions.dedupe_key` (unique per org) and `needs_human` | Never double-send (Phase 5) and human inbox (Phase 6) without later schema changes |
| 13 | 2026-12-04 | shadcn/ui components vendored from the shadcn GitHub repo (`scripts/vendor-shadcn.sh`) | Sandbox proxy blocks ui.shadcn.com; same source as the CLI |
| 14 | 2026-12-04 | Web pages are client components using TanStack Query; auth token in Supabase session / localStorage (dev) | Matches "Next.js logs in, FastAPI verifies"; no server-side session needed yet |
| 15 | 2026-12-04 | Commits carry no AI co-author/session trailers; author is the repo owner | Owner's request |
| 16 | 2026-12-04 | **No mocked Zoho**: Zoho is tested via security logic + an opt-in live test (`ZOHO_LIVE_*`) against real Zoho Books | Owner's request ("no mock") |
| 17 | 2026-12-04 | Zoho OAuth `state` = Fernet-encrypted `{org, user, nonce}` with 10-min TTL; callback re-checks owner/admin membership | Callback has no bearer token; org must come from something we signed |
| 18 | 2026-12-04 | Zoho amounts parsed with `json.loads(parse_float=Decimal)`; Excel floats via `repr()`; >2 decimals rejected, never rounded | Paise must be exact |
| 19 | 2026-12-04 | One Zoho org can link to only one tenant (`UNIQUE(provider, external_account_id)`) | Prevents two tenants syncing the same books |
| 20 | 2026-12-04 | Re-import/sync upserts by invoice number (or Zoho id) and **never lowers** `amount_paid_paise` | Payments recorded by us (Razorpay) must not be undone by an older export |
| 21 | 2026-12-04 | Per-row audit only when an existing invoice's money/status changes; one summary audit per import | 5,000 "create" audit rows add noise; changes to money are what matter |
| 22 | 2026-12-04 | Import progress commits every 500 rows; a crash leaves a partial import that is safe to re-run (idempotent upsert) | Visible progress for large files |
| 23 | 2026-12-04 | Header row auto-detected in the first 15 rows | Tally/Busy exports put company name + period above the header |
| 24 | 2026-12-04 | Files on local disk under `orgs/{org_id}/...` (Docker volume shared by api + worker); move to Supabase Storage/S3 at deploy | Simple now, same paths later |
| 25 | 2026-12-04 | TanStack Table **v9** (`useTable` + `tableFeatures({})`), server-side paging | Installed version; API does filtering so RLS scopes every row |
