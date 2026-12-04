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
