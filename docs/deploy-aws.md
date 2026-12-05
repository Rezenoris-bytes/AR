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
 Login: built into the app (email + password; hashes stored in your own Postgres).
```

Rough monthly cost (on-demand, check the AWS pricing calculator): EC2 t3.medium ~US$30–35, RDS db.t4g.micro + 20 GB ~US$15–20,
Elastic IP/EBS/backups a few dollars. About **US$50–60 (≈ ₹4,500–5,000)**. Savings Plans / reserved instances cut it by ~30–40%.

You need: an AWS account, a domain (e.g. from GoDaddy or Route 53), ~1–2 hours.

---

## Free-tier setup (start here for a pilot)

**How "free" works on AWS today.** Accounts opened **after 15 July 2025** get up to **US$200 in credits**
(US$100 at sign-up + up to US$100 for trying services). If you pick the **Free plan** at sign-up you are never charged;
it ends after **6 months or when the credits run out**, whichever is first. Then you click *Upgrade to Paid plan*
to keep running (and start paying). Accounts opened before that date keep the old 12-month free tier
(t2/t3.micro + RDS micro, 750 h/month each). Check the current rules on the AWS Free Tier page; they change.

**What to run so the credits last 6 months:** one small server with *everything* on it, including Postgres:

| | Free-tier setup | Full setup (below) |
|---|---|---|
| Server | EC2 **t3.small** or **t4g.small** (2 GB, marked *Free tier eligible*) | t3.medium |
| Database | Postgres container on the same server (`--profile db`) + nightly backups | RDS |
| Approx. cost from credits | ~US$22–25/month (server ~16, 30 GB disk ~3, public IP ~4) | ~US$50–60/month |
| Lasts on US$200 credits | the full 6 months of the Free plan | ~3–4 months |

Do **not** pick t3.micro / t4g.micro (1 GB): the app plus database will run out of memory.

**No domain yet?** Use the free *sslip.io* names, which point at your Elastic IP (dots become dashes):
`API_DOMAIN=api.13-234-56-78.sslip.io` and `WEB_DOMAIN=app.13-234-56-78.sslip.io` (with your own IP).
Caddy still gets real HTTPS certificates, so WhatsApp and Zoho work. Skip the DNS step.
When you buy a domain later: add the two A records, change `API_DOMAIN`, `WEB_DOMAIN`, `CORS_ORIGINS`, `WEB_URL`,
`ZOHO_REDIRECT_URI` in `deploy.env`, re-run the `up -d --build` command, and update the URLs in Zoho and Meta.

Steps (the full guide below explains each one; differences are listed here):
1. Create the AWS account, choose **Free plan**, region **Mumbai**. Create an **AWS Budget** of US$5 with email alert
   (also earns credits) and turn on MFA for the root user.
2. Security group `collect-app` only (HTTP/HTTPS). **Skip RDS and `collect-db`.**
3. Launch EC2 **t3.small** (or t4g.small), Ubuntu 24.04, 30 GB gp3, IAM role `AmazonSSMManagedInstanceCore`,
   Elastic IP. Install Docker and clone the repo as in step 3 below, then add swap (needed while building):
   ```bash
   sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```
4. DNS exactly as step 5 below (skip it with sslip.io). Login needs no outside service (step 4).
5. `deploy.env`: fill the **Postgres on THIS server** block:
   ```bash
   openssl rand -hex 24   # run three times: POSTGRES_SUPERUSER_PASSWORD, APP_OWNER_PASSWORD, APP_USER_PASSWORD
   ```
   ```
   DATABASE_URL=postgresql+psycopg://app_user:<APP_USER_PASSWORD>@postgres:5432/collect
   MIGRATION_DATABASE_URL=postgresql+psycopg://app_owner:<APP_OWNER_PASSWORD>@postgres:5432/collect
   API_WORKERS=1
   CELERY_CONCURRENCY=2
   ```
   plus everything else from step 6 below.
6. Start with both profiles:
   ```bash
   docker compose -f docker-compose.prod.yml --env-file deploy.env --profile web --profile db up -d --build
   curl https://api.example.in/health
   ```
   The database roles are created automatically on first start (`infra/postgres/init-prod.sh`).
7. **Backups (important, the database lives on this server):**
   ```bash
   crontab -e
   # add:  30 2 * * * /home/ubuntu/collect-agent/scripts/backup-db.sh >> /home/ubuntu/backup.log 2>&1
   ```
   Also EC2 → *Lifecycle Manager* → daily snapshot of the server disk, keep 7. Optional: an S3 bucket in Mumbai
   for off-server copies (`BACKUP_S3_BUCKET` in `deploy.env`, give the server's IAM role `s3:PutObject` on it).
8. Around month 5: either upgrade to the Paid plan (same setup ≈ ₹2,000/month), or move to the full setup.

**PostgreSQL installed directly on the server (apt) instead of the Docker one:**
```bash
sudo apt-get install -y postgresql
sudo -u postgres env APP_OWNER_PASSWORD=<pw> APP_USER_PASSWORD=<pw> sh ~/collect-agent/infra/postgres/init-prod.sh
PGCONF=$(sudo -u postgres psql -tAc "show config_file"); PGHBA=$(sudo -u postgres psql -tAc "show hba_file")
echo "listen_addresses = '*'" | sudo tee -a "$PGCONF"
echo "host collect app_user,app_owner 172.16.0.0/12 scram-sha-256" | sudo tee -a "$PGHBA"
sudo systemctl restart postgresql
```
Port 5432 stays closed to the internet (the security group does not allow it); only Docker containers on this
server can connect. In `deploy.env` use host `host.docker.internal` instead of `postgres`, leave out
`POSTGRES_SUPERUSER_PASSWORD`, and start **without** `--profile db`. `scripts/backup-db.sh` handles both setups.

Moving to RDS later: `scripts/backup-db.sh`, then `pg_restore` the dump into RDS, change the two URLs in `deploy.env`,
drop `--profile db`.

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

## 4. Login
Built in: people sign up on the login page with email + password (hashed with scrypt, stored in your Postgres).
In `deploy.env` set `AUTH_JWT_SECRET` (`openssl rand -hex 32`). After you and your team have signed up,
set `ALLOW_SIGNUP=false` and run `docker compose ... up -d` so strangers can't create accounts.
After 10 wrong passwords an email is locked for 15 minutes.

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
- `AUTH_JWT_SECRET` (`openssl rand -hex 32`), `ALLOW_SIGNUP=true` (set false after your team signs up)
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
