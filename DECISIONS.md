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
| 26 | 2026-12-05 | **Razorpay skipped for now**; invoices carry an optional payment link (manual, import column, or Zoho invoice URL) | Owner's direction: Zoho first. `payments.source` already allows `razorpay` for later |
| 27 | 2026-12-05 | Everything per org is configurable: rules, templates (per language), custom fields, saved views, ageing buckets, send window, Sundays, rate limit, AI on/off + threshold, auto-reply | Owner's direction ("everything is customizable"); defaults are seeded and editable |
| 28 | 2026-12-05 | Reminder dedupe key = invoice + offset + **scheduled date**; a missed slot can still go out up to `REMINDER_CATCHUP_DAYS` (3) later | Never double-send, but a server outage or a closed send window doesn't silently drop reminders |
| 29 | 2026-12-05 | Per run only the **latest** due rule per invoice is sent; one rule per offset | After an outage a customer gets one message, not three |
| 30 | 2026-12-05 | Reminders mode off → dry_run → live, default **off**; skipped sends are recorded with a reason | Owners can see exactly what would happen before anything is sent |
| 31 | 2026-12-05 | Template language follows the customer (`en` fallback); a template line whose variables are all empty is dropped | No "Pay here: " line when an invoice has no link |
| 32 | 2026-12-05 | Custom field values stored as strings in a `custom` JSONB column; filters `cf=key:value` | One schema for any tracker layout (salesperson, remarks, region…) without migrations |
| 33 | 2026-12-05 | Saved views store the filter JSON and are applied **server-side** (`view_id`) | Same results in the list, exports and counts; RLS still scopes every row |
| 34 | 2026-12-05 | Re-import / Zoho sync record a `payments` row when the paid amount goes up | Collections reports and timelines include payments made outside the app |
| 35 | 2026-12-05 | AI classifier: Claude Haiku via structured output, low effort, cached system prompt; no key → everything goes to the inbox | Cheap and fast; the app works without AI |
| 36 | 2026-12-05 | Paid claim → reminders paused 3 days + inbox; dispute → invoice disputed + inbox; promise → reminders wait until the promised date, missed promises checked hourly | A person confirms money claims; customers aren't chased while a promise is open |
| 37 | 2026-12-05 | Messages from numbers not linked to any org are ignored and audited with the last 4 digits only | No cross-tenant guessing; minimal personal data |
| 38 | 2026-12-05 | Several invoices of one customer can each get a reminder the same day | Simpler and explicit per invoice; can be grouped later |
| 39 | 2026-12-05 | A repeated manual payment reference (UTR/cheque no.) returns 409 | Almost always the same payment entered twice |
| 40 | 2026-12-05 | JSON logs with request_id / org_id / user_id; Sentry errors only, no bodies, locals or user info | Debug per tenant without sending customer phones or messages abroad |
| 41 | 2026-12-05 | API refuses to start in production with unsafe settings (dev login, dev key, owner DB role, missing webhook secrets, localhost CORS) | Misconfiguration fails loudly at deploy, not with customer data |
| 42 | 2026-12-05 | Prod: Supabase Mumbai (session pooler, custom roles), API/worker/beat on an India VPS with Docker + Caddy, web on Vercel | Data stays in India; one small server is enough for the MVP |
| 43 | 2026-12-05 | Custom field type **tags** (several labels per customer/invoice, JSON array, case-insensitive, optional fixed list, max 20) | Owner: teams tag and filter their own way (region, key account, slow payer) |
| 44 | 2026-12-05 | Invoices filter by **customer** fields (`ccf=region:South`), saved views can store them; invoice imports can fill customer fields (`customer:<key>` mapping) | Region lives on the customer, trackers have one row per invoice |
| 45 | 2026-12-05 | Dashboard breakdown by any dropdown/tags/text field; tag rows can add up to more than the total (shown in the card) | One generic report instead of a fixed "by region" screen |
| 46 | 2026-12-05 | Free-tier deploy: everything incl. Postgres on one t3.small (`--profile db`), roles created from env passwords, nightly pg_dump + EBS snapshots | New AWS accounts get credits for 6 months; RDS + t3.medium would use them up in ~3–4 |
| 47 | 2026-12-05 | Built-in email + password login replaces Supabase Auth (owner's choice): scrypt hashes in `user_credentials` (app_user can insert, never read; login via `auth_lookup` SECURITY DEFINER), HS256 JWT signed with `AUTH_JWT_SECRET`, 7-day tokens, 10 failed logins/email/15 min lock (Redis), `ALLOW_SIGNUP` switch | No outside service to set up; Supabase tokens still accepted if `SUPABASE_URL` is set |
| 48 | 2026-12-05 | Team invites and password resets are links an owner/admin copies and shares (WhatsApp/email), not emails we send | No email service to set up; SMEs share on WhatsApp anyway. Invite works only for the invited email, once, 7 days; reset link once, 24 h; only token hashes stored |
| 49 | 2026-12-07 | Follow-up tasks: `follow_ups` tenant table (customer, optional invoice, title, due date, assignee); Overdue/Today/Upcoming by the org's local date; completing one adds a remark to the customer timeline; members+ edit, viewers read | Staff need a dated to-do list per person; reusing remarks keeps one history per customer |
