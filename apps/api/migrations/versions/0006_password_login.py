"""built-in email + password login (no external auth provider needed)

Hashes live in their own table that app_user can insert into (for itself) but never read.
Login looks a hash up through a SECURITY DEFINER function owned by app_resolver.

Revision ID: 0006
Revises: 0005
"""
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE user_credentials (
            user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            email_lower text NOT NULL UNIQUE,
            password_hash text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        ALTER TABLE user_credentials ENABLE ROW LEVEL SECURITY;
        ALTER TABLE user_credentials FORCE ROW LEVEL SECURITY;
        CREATE POLICY cred_insert ON user_credentials FOR INSERT TO app_user
            WITH CHECK (user_id = app_current_user());
        GRANT INSERT ON user_credentials TO app_user;

        GRANT SELECT (user_id, email_lower, password_hash) ON user_credentials TO app_resolver;
        CREATE POLICY resolver_read ON user_credentials FOR SELECT TO app_resolver USING (true);
        CREATE FUNCTION auth_lookup(p_email text) RETURNS TABLE (user_id uuid, password_hash text)
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
            $$ SELECT user_id, password_hash FROM user_credentials WHERE email_lower = lower(p_email) $$;
        REVOKE ALL ON FUNCTION auth_lookup(text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION auth_lookup(text) TO app_user;
        GRANT CREATE ON SCHEMA public TO app_resolver;
        ALTER FUNCTION auth_lookup(text) OWNER TO app_resolver;
        REVOKE CREATE ON SCHEMA public FROM app_resolver;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS auth_lookup(text)")
    op.execute("DROP TABLE IF EXISTS user_credentials")
