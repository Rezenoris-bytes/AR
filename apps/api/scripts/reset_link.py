"""Make a one-time password reset link from the server, e.g. when the only owner forgot their password.

    docker compose -f docker-compose.prod.yml --env-file deploy.env run --rm api \
        python -m scripts.reset_link you@example.com

Connects with MIGRATION_DATABASE_URL (app_owner); only that role may run admin_create_password_reset.
The link works once and expires in 24 hours. Treat it like a password.
"""
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, text

from app.auth import new_link_token
from app.config import get_settings


def main(email: str) -> int:
    s = get_settings()
    token, digest = new_link_token()
    eng = create_engine(s.migration_database_url)
    with eng.begin() as c:
        uid = c.scalar(text("SELECT admin_create_password_reset(:e, :h, :x)"),
                       {"e": email, "h": digest, "x": datetime.now(UTC) + timedelta(hours=24)})
    eng.dispose()
    if uid is None:
        print(f"No account with email {email}", file=sys.stderr)
        return 1
    print(f"{s.web_url.rstrip('/')}/reset-password?token={token}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
