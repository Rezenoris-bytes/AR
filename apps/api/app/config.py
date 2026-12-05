from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "development"  # development | test | production

    # API connects as app_user (RLS enforced). Migrations use the owner role.
    database_url: str = "postgresql+psycopg://app_user:app_user@localhost:5432/collect"
    migration_database_url: str = "postgresql+psycopg://app_owner:app_owner@localhost:5432/collect"
    redis_url: str = "redis://localhost:6379/0"

    # Auth: built-in email + password. Tokens are HS256 JWTs signed with this secret (32+ chars).
    auth_jwt_secret: str | None = None
    auth_token_hours: int = 24 * 7
    # Anyone can create an account while true. Set false once your team has signed up.
    allow_signup: bool = True
    # Optional, legacy: accept Supabase tokens instead (JWKS from the URL, or its HS256 secret).
    supabase_url: str | None = None
    supabase_jwt_secret: str | None = None
    jwt_audience: str = "authenticated"
    # Dev only: /auth/dev-token mints tokens for any email without a password.
    auth_dev_mode: bool = False

    # Fernet key for per-tenant secrets (Zoho/WhatsApp/Razorpay tokens).
    secrets_encryption_key: str | None = None

    # Files (imports, error reports). Local disk now; paths are orgs/{org_id}/...
    storage_dir: str = "./storage"
    max_upload_mb: int = 20
    # Run Celery tasks inline (tests / no worker).
    celery_eager: bool = False

    # Zoho Books (India data centre). One OAuth client for the app; each org connects its own Zoho.
    zoho_client_id: str | None = None
    zoho_client_secret: str | None = None
    zoho_accounts_url: str = "https://accounts.zoho.in"
    zoho_api_url: str = "https://www.zohoapis.in/books/v3"
    zoho_redirect_uri: str = "http://localhost:8000/integrations/zoho/callback"
    web_url: str = "http://localhost:3000"

    # Meta WhatsApp Cloud API. One Meta app for the platform; each org stores its own
    # phone_number_id + access token (encrypted). The app secret signs webhooks.
    whatsapp_app_secret: str | None = None
    whatsapp_verify_token: str | None = None
    graph_api_url: str = "https://graph.facebook.com/v23.0"
    # How many days late a reminder may still go out (covers Sundays / outside-window days).
    reminder_catchup_days: int = 3

    # AI reply classification (Claude Haiku). Without a key, every reply goes to the human inbox.
    anthropic_api_key: str | None = None
    ai_model: str = "claude-haiku-5-5"

    cors_origins: list[str] = ["http://localhost:3000"]
    sentry_dsn: str | None = None


    def production_problems(self) -> list[str]:
        """Settings that must be right before real customer data goes in. Empty list = ready."""
        if self.env != "production":
            return []
        p = []
        if self.auth_dev_mode:
            p.append("AUTH_DEV_MODE must be false")
        if self.auth_jwt_secret is not None and len(self.auth_jwt_secret) < 32:
            p.append("AUTH_JWT_SECRET must be at least 32 characters")
        elif not (self.auth_jwt_secret or self.supabase_url or self.supabase_jwt_secret):
            p.append("AUTH_JWT_SECRET is required")
        if not self.secrets_encryption_key:
            p.append("SECRETS_ENCRYPTION_KEY is required")
        elif self.secrets_encryption_key == DEV_FERNET_KEY:
            p.append("SECRETS_ENCRYPTION_KEY is the public development key")
        if "app_owner" in self.database_url or "postgres:" in self.database_url.split("@")[0]:
            p.append("DATABASE_URL must use the RLS-restricted app_user role")
        if not self.whatsapp_app_secret or not self.whatsapp_verify_token:
            p.append("WHATSAPP_APP_SECRET and WHATSAPP_VERIFY_TOKEN are required for webhooks")
        if any(o.startswith("http://localhost") for o in self.cors_origins):
            p.append("CORS_ORIGINS still contains localhost")
        return p


# Shipped in docker-compose.yml for local use only; refused in production.
DEV_FERNET_KEY = "kQ4sP1a8h0m3Tq0W5n1p2c3r4s5t6u7v8w9x0y1z2A0="


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if problems := s.production_problems():
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    return s
