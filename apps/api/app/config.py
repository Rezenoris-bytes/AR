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

    cors_origins: list[str] = ["http://localhost:3000"]
    sentry_dsn: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
