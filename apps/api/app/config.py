from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "development"  # development | test | production

    # API connects as app_user (RLS enforced). Migrations use the owner role.
    database_url: str = "postgresql+psycopg://app_user:app_user@localhost:5432/collect"
    migration_database_url: str = "postgresql+psycopg://app_owner:app_owner@localhost:5432/collect"
    redis_url: str = "redis://localhost:6379/0"

    # Auth: Supabase. HS256 secret (legacy/dev) or JWKS from the project URL.
    supabase_url: str | None = None
    supabase_jwt_secret: str | None = None
    jwt_audience: str = "authenticated"
    # Dev only: /auth/dev-token mints HS256 tokens signed with supabase_jwt_secret.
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
