# CLAUDE.md: AI Receivables Collection Agent for Indian SMEs

Build brief for coding agents. The full original brief is summarised here; the market analysis is in `docs/market-analysis.md`, decisions in `DECISIONS.md`.

## Working rules
- Ship the smallest working version, then improve. One phase at a time; stop after each phase with: what was built, how to run, test results, UI description, decisions/open questions. Wait for "go".
- Small commits. Tests for money logic and tenant isolation must never break.
- Never commit secrets (`.env` + `.env.example`). Unclear → sensible choice, log it in `DECISIONS.md`.

## Product
AI agent that **collects** B2B receivables for Indian SMEs (distributors, wholesalers, manufacturers, agencies): WhatsApp reminders with Razorpay/UPI links, understands replies (promise / dispute / already paid / question) with an LLM, auto-marks paid via webhook, dashboard, strict multi-tenancy.

**Data sources (priority, per owner):** Excel/CSV upload **and Zoho Books** first. Tally/Busy later.
Not in MVP (design for it): voice (Pipecat), bank reconciliation, Tally two-way sync, payment prediction.

## Stack (do not change without asking)
Monorepo: `apps/web` Next.js App Router + TS + Tailwind + shadcn/ui (TanStack Query/Table, types from FastAPI OpenAPI via `openapi-typescript`) · `apps/api` Python 3.12 FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic · Postgres (Supabase Mumbai in prod) · Built-in email + password auth (FastAPI issues + verifies HS256 JWT; owner chose no Supabase, Dec 2026) · Celery + Beat + Redis · Meta WhatsApp Cloud API · Gemini Flash or Claude Haiku (structured output) · Razorpay Payment Links · pandas + openpyxl · SQLAdmin · Sentry.

## Non-negotiables
**Money:** integer paise (BIGINT), never floats. Import totals exactly as the source shows (keep round-off, don't recompute GST). Format only at display (`en-IN`, INR). Tests: partial, overpayment, display rounding, aging buckets sum = outstanding.

**Tenant isolation:** shared DB, `org_id` on every tenant table + `(org_id, …)` index; RLS ENABLE + FORCE; API connects as `app_user` (not superuser, not owner, no BYPASSRLS), migrations as `app_owner`; per-request `set_config('app.current_org_id', …, true)` from JWT → user → membership (never from body/URL; `X-Org-Id` only selects among the user's own memberships); Celery tasks take `org_id` explicitly (`tenant_task`); webhooks resolve org from trusted mapping via `resolve_org_by_*` SECURITY DEFINER functions, verify signatures; Redis keys `org:{org_id}:…`, storage `orgs/{org_id}/…`; per-tenant secrets Fernet-encrypted, never returned; roles owner/admin/member/viewer; append-only `audit_logs`; isolation tests (API + raw SQL + Celery) in CI.

**Compliance:** `whatsapp_opt_in` + timestamp + source, no opt-in → no send; Utility templates outbound, free-form only within 24h of customer reply; send window 10:00–19:00 IST per org, optional skip Sundays; India region; DPDP basics (consent, purpose, deletion).

## Phases
1. ✅ Market analysis
2. ✅ Skeleton + auth + tenancy + isolation tests
3. ✅ Customers + invoices CRUD UI, Excel/CSV import (mapping screen, Celery job, row-level error report, 5,000 rows), **Zoho Books connect + invoice/contact sync**
4. ⏭ Skipped for now (owner: Zoho first). Razorpay payment links (`reference_id = invoice.id`, partial allowed) + idempotent webhook
5. ✅ Reminder engine (default −3/0/+3/+7/+15/+30, send window, opt-in, pause/promise/dispute states, dedupe invoice+rule+date, delivery webhooks)
6. ✅ AI reply handling (structured JSON intent, actions, confidence < 0.7 → human inbox, Hindi/English/Hinglish ≥ 90% on 20 samples, missed-promise check) — live 20-sample eval pending an API key
7. ✅ Dashboard (cards, aging chart, tables, customer timeline; numbers reconcile in tests)
8. ✅ Hardening + deploy (Sentry, structured logs with org_id, seed demo org, Vercel + India VPS + Supabase Mumbai, README)

## Repo conventions
- API: `apps/api/app` (`deps.py` tenant dependency, `db.py` tenant sessions, `money.py`, `models.py`, `routers/`), migrations in `apps/api/migrations/versions` (RLS in `0002`). New tenant table ⇒ add RLS policy + grant in a migration + isolation test.
- Web: org id in every TanStack Query key (`["org", orgId, …]`). Regenerate API types with `npm run gen:api` after API changes.
- shadcn components are vendored by `scripts/vendor-shadcn.sh` (sandbox blocks ui.shadcn.com); `npx shadcn add` is fine elsewhere.
