import pytest

from app.config import DEV_FERNET_KEY, Settings


def prod(**kw) -> Settings:
    base = dict(env="production", auth_dev_mode=False, supabase_url="https://x.supabase.co",
                secrets_encryption_key="A" * 43 + "=",
                database_url="postgresql+psycopg://app_user:pw@db:5432/postgres",
                whatsapp_app_secret="s", whatsapp_verify_token="v", cors_origins=["https://app.example.in"])
    base.update(kw)
    return Settings(**base)


def test_good_production_config_has_no_problems():
    assert prod().production_problems() == []


@pytest.mark.parametrize("kw, needle", [
    ({"auth_dev_mode": True}, "AUTH_DEV_MODE"),
    ({"secrets_encryption_key": DEV_FERNET_KEY}, "public development key"),
    ({"secrets_encryption_key": None}, "SECRETS_ENCRYPTION_KEY"),
    ({"database_url": "postgresql+psycopg://app_owner:pw@db/postgres"}, "app_user"),
    ({"whatsapp_app_secret": None}, "WHATSAPP"),
    ({"cors_origins": ["http://localhost:3000"]}, "CORS"),
    ({"supabase_url": None, "supabase_jwt_secret": None}, "SUPABASE"),
])
def test_unsafe_production_config_is_refused(kw, needle):
    assert any(needle in p for p in prod(**kw).production_problems())


def test_development_is_never_blocked():
    assert prod(env="development", auth_dev_mode=True).production_problems() == []
