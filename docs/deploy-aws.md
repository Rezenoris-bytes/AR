# Deploy on AWS (Mumbai, ap-south-1)

Everything runs in **AWS Mumbai** so customer data stays in India.

```
                 ┌──────────────── EC2 (Ubuntu, Docker) ────────────────┐
 users ──https──▶│ Caddy (TLS) ─▶ web (Next.js)   app.example.in        │
 Meta/Zoho ─────▶│            └─▶ api (FastAPI)   api.example.in        │
                 │ worker + beat (Celery) · redis · files on EBS         │
                 └───────────────────────┬──────────────────────────────┘
                                         │ private network, TLS
                                 ┌───────▼────────┐
                                 │ RDS PostgreSQL │  (not public)
                                 └────────────────┘
 Login: Supabase Auth (project in Mumbai). Only login data lives there.
```

Rough monthly cost (on-demand, check the AWS pricing calculator): EC2 t3.medium ~US$30–35, RDS db.t4g.micro + 20 GB ~US$15–20,
Elastic IP/EBS/backups a few dollars. About **US$50–60 (≈ ₹4,500–5,000)**. Savings Plans / reserved instances cut it by ~30–40%.

You need: an AWS account, a domain (e.g. from GoDaddy or Route 53), a free Supabase account (login only), ~1–2 hours.

---

## 1. Network and security groups
In the AWS console, region **Asia Pacific (Mumbai) ap-south-1**. Use the default VPC.

Create two security groups (EC2 → Security Groups):

| Name | Inbound rules |
|---|---|
| `collect-app` | HTTP 80 and HTTPS 443 from `0.0.0.0/0`. **No SSH** (we use Session Manager), or SSH 22 from *your IP only* |
| `collect-db` | PostgreSQL 5432 **from security group `collect-app` only** |

## 2. Database: RDS PostgreSQL
RDS → Create database:
- Engine **PostgreSQL 16**, template *Production* or *Free tier* to start, **Single-AZ** (Multi-AZ later).
- Instance `db.t4g.micro` (upgrade to `db.t4g.small` when you have many customers), storage 20 GB gp3, autoscaling on.
- Master username `postgres_admin`, a long generated password (save it in your password manager).
- **Public access: No.** Security group: `collect-db`.
- Initial database name: `collect`. Backups: 7 days. Encryption: on (default). Deletion protection: on.

Create the app roles (once). From the EC2 server after step 3:
```bash
sudo apt-get install -y postgresql-client
# edit the two CHANGE-ME passwords first (long random strings, saved in your password manager)
nano ~/collect-agent/infra/postgres/supabase.sql
psql "host=<rds-endpoint> dbname=collect user=postgres_admin sslmode=require" -f ~/collect-agent/infra/postgres/supabase.sql
```
(`supabase.sql` works on RDS too: it creates `app_owner` for migrations, `app_user` for the app with Row-Level Security, and `app_resolver`.)

## 3. Server: EC2
EC2 → Launch instance:
- **Ubuntu Server 24.04 LTS**, type `t3.medium` (2 vCPU, 4 GB).
- Storage: 30 GB gp3, encrypted.
- Security group: `collect-app`.
- IAM role with **AmazonSSMManagedInstanceCore** (lets you open a shell from the console with Session Manager, no SSH key needed).
- Advanced → Metadata version: **IMDSv2 only**.

Allocate an **Elastic IP** and associate it with the instance (so the IP never changes).

Connect: EC2 → instance → *Connect* → *Session Manager*. Then:
```bash
sudo apt-get update && sudo apt-get -y upgrade
sudo apt-get install -y docker.io docker-compose-v2 git unattended-upgrades
sudo usermod -aG docker $USER && newgrp docker
git clone https://github.com/Rezenoris-bytes/AR.git ~/collect-agent
```
(The repository is private: use a GitHub fine-grained token with read access when git asks for a password, or a deploy key.)

## 4. Login: Supabase Auth
supabase.com → New project → region **Mumbai (ap-south-1)**. Authentication → enable Email. Copy:
- Project URL → `SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_URL`
- anon key → `NEXT_PUBLIC_SUPABASE_ANON_KEY`
- Authentication → URL configuration → Site URL `https://app.example.in`

## 5. DNS
At your domain provider, add two **A records** pointing to the Elastic IP:
`api.example.in` and `app.example.in`. Wait until `ping api.example.in` shows the Elastic IP.

## 6. Settings file
```bash
cd ~/collect-agent
cp deploy.env.example deploy.env && chmod 600 deploy.env
nano deploy.env
```
Fill in:
- `API_DOMAIN=api.example.in`, `WEB_DOMAIN=app.example.in`
- `DATABASE_URL=postgresql+psycopg://app_user:<pw>@<rds-endpoint>:5432/collect?sslmode=require`
- `MIGRATION_DATABASE_URL=postgresql+psycopg://app_owner:<pw>@<rds-endpoint>:5432/collect?sslmode=require`
- `SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`
- `SECRETS_ENCRYPTION_KEY`: generate with
  `docker run --rm python:3.12-slim sh -c "pip -q install cryptography && python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"`
  **Back it up** (password manager and/or AWS Systems Manager → Parameter Store, SecureString). Lose it and all saved Zoho/WhatsApp connections must be redone.
- `CORS_ORIGINS=["https://app.example.in"]`, `WEB_URL=https://app.example.in`
- `ZOHO_*`, `ZOHO_REDIRECT_URI=https://api.example.in/integrations/zoho/callback`
- `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` (any long random string)
- optional `ANTHROPIC_API_KEY`, `SENTRY_DSN`

The API refuses to start if something critical is missing or unsafe and prints what to fix.

## 7. Start
```bash
docker compose -f docker-compose.prod.yml --env-file deploy.env --profile web up -d --build
docker compose -f docker-compose.prod.yml --env-file deploy.env ps
curl https://api.example.in/health        # {"status":"ok","database":"ok","redis":"ok"}
```
Open `https://app.example.in`, sign up, create your organisation. Caddy gets the HTTPS certificates automatically.

## 8. Connect the outside services
- **Zoho console**: redirect URI `https://api.example.in/integrations/zoho/callback`.
- **Meta (WhatsApp)**: callback `https://api.example.in/webhooks/whatsapp`, verify token = `WHATSAPP_VERIFY_TOKEN`,
  subscribe to `messages`. Then in the app: Settings → WhatsApp.
- Start reminders in **Dry run** for a few days, then **Live**.

## 9. Updates
```bash
cd ~/collect-agent && git pull
docker compose -f docker-compose.prod.yml --env-file deploy.env --profile web up -d --build
```
Migrations run automatically (`migrate` service) before the API starts.

## 10. Backups and monitoring
- RDS: automated backups (7–35 days) + take a manual snapshot before big changes.
- EBS (uploaded files): EC2 → Lifecycle Manager → daily snapshot policy for the instance volume, keep 7.
- CloudWatch: alarm on EC2 *StatusCheckFailed* and RDS *FreeStorageSpace* / *CPUUtilization*.
- Uptime: any free monitor (e.g. UptimeRobot) on `https://api.example.in/health`.
- Logs: `docker compose -f docker-compose.prod.yml logs -f api worker` (JSON lines with `org_id`).
- Errors: set `SENTRY_DSN` (no customer phone numbers or messages are sent).

## Security checklist
- [ ] RDS *not* publicly accessible; only `collect-app` can reach port 5432
- [ ] No SSH open to the world (Session Manager or your IP only)
- [ ] `deploy.env` is `chmod 600` and never committed (it is git-ignored)
- [ ] `SECRETS_ENCRYPTION_KEY` backed up outside the server
- [ ] AWS root account has MFA; daily work uses an IAM user/role
- [ ] AWS Budgets alert (e.g. at US$80/month)
- [ ] `unattended-upgrades` installed (security patches)

## Growing later
- More customers: bigger EC2 (t3.large), RDS `db.t4g.small` + Multi-AZ.
- Redis → ElastiCache, files → S3, several API servers behind an Application Load Balancer.
- Web app on Vercel or AWS Amplify instead of the server: skip `--profile web`, leave `WEB_DOMAIN` empty.
