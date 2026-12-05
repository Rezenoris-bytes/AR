"""team invites (link-based) and password reset links

org_invites: normal tenant table (RLS by org). Accepting happens before the user is a member, so the
invite is looked up by token hash through invite_lookup (SECURITY DEFINER, app_resolver).
password_resets: no app_user access at all; created and used only through SECURITY DEFINER functions
that check who may create a link (owner/admin of an org the target belongs to; admins can't reset owners).
Only token hashes are stored.

Revision ID: 0007
Revises: 0006
"""
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE org_invites (
            id uuid PRIMARY KEY,
            org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            email varchar(320) NOT NULL,
            role varchar(20) NOT NULL CONSTRAINT invite_role_valid CHECK (role IN ('admin', 'member', 'viewer')),
            token_hash char(64) NOT NULL UNIQUE,
            invited_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            accepted_at timestamptz,
            accepted_by uuid REFERENCES users(id) ON DELETE SET NULL,
            revoked_at timestamptz
        );
        CREATE INDEX ix_org_invites_org ON org_invites (org_id, created_at);
        ALTER TABLE org_invites ENABLE ROW LEVEL SECURITY;
        ALTER TABLE org_invites FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON org_invites
            USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
        GRANT SELECT, INSERT, UPDATE, DELETE ON org_invites TO app_user;

        CREATE TABLE password_resets (
            token_hash char(64) PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            used_at timestamptz
        );
        ALTER TABLE password_resets ENABLE ROW LEVEL SECURITY;
        ALTER TABLE password_resets FORCE ROW LEVEL SECURITY;

        -- what the resolver may touch
        GRANT SELECT (id, org_id, email, role, token_hash, expires_at, accepted_at, revoked_at)
            ON org_invites TO app_resolver;
        CREATE POLICY resolver_read ON org_invites FOR SELECT TO app_resolver USING (true);
        GRANT SELECT (id, name) ON organizations TO app_resolver;
        GRANT SELECT (org_id, user_id, role) ON memberships TO app_resolver;
        CREATE POLICY resolver_read ON memberships FOR SELECT TO app_resolver USING (true);
        GRANT SELECT (id, email) ON users TO app_resolver;
        CREATE POLICY resolver_read ON users FOR SELECT TO app_resolver USING (true);
        GRANT SELECT, INSERT, UPDATE ON password_resets TO app_resolver;
        CREATE POLICY resolver_all ON password_resets TO app_resolver USING (true) WITH CHECK (true);
        GRANT INSERT, UPDATE (password_hash, updated_at) ON user_credentials TO app_resolver;
        CREATE POLICY resolver_insert ON user_credentials FOR INSERT TO app_resolver WITH CHECK (true);
        CREATE POLICY resolver_update ON user_credentials FOR UPDATE TO app_resolver USING (true) WITH CHECK (true);

        CREATE FUNCTION invite_lookup(p_token_hash text)
            RETURNS TABLE (id uuid, org_id uuid, org_name text, email text, role text,
                           expires_at timestamptz, accepted_at timestamptz, revoked_at timestamptz)
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
            $$ SELECT i.id, i.org_id, o.name, i.email, i.role, i.expires_at, i.accepted_at, i.revoked_at
               FROM org_invites i JOIN organizations o ON o.id = i.org_id
               WHERE i.token_hash = p_token_hash $$;

        -- caller = app_current_user() acting in app_current_org()
        CREATE FUNCTION create_password_reset(p_user uuid, p_token_hash text, p_expires timestamptz)
            RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public AS
            $$
            BEGIN
              IF NOT EXISTS (
                SELECT 1 FROM memberships me JOIN memberships them ON them.org_id = me.org_id
                WHERE me.user_id = app_current_user() AND me.org_id = app_current_org()
                  AND me.role IN ('owner', 'admin') AND them.user_id = p_user
                  AND (me.role = 'owner' OR them.role <> 'owner')
              ) THEN
                RETURN false;
              END IF;
              INSERT INTO password_resets (token_hash, user_id, created_by, expires_at)
                VALUES (p_token_hash, p_user, app_current_user(), p_expires);
              RETURN true;
            END $$;

        -- server command line only (executable by app_owner, not by the app)
        CREATE FUNCTION admin_create_password_reset(p_email text, p_token_hash text, p_expires timestamptz)
            RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public AS
            $$
            DECLARE uid uuid;
            BEGIN
              SELECT u.id INTO uid FROM users u WHERE lower(u.email) = lower(p_email);
              IF uid IS NOT NULL THEN
                INSERT INTO password_resets (token_hash, user_id, expires_at) VALUES (p_token_hash, uid, p_expires);
              END IF;
              RETURN uid;
            END $$;

        CREATE FUNCTION use_password_reset(p_token_hash text, p_new_hash text)
            RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public AS
            $$
            DECLARE uid uuid;
            BEGIN
              UPDATE password_resets SET used_at = now()
                WHERE token_hash = p_token_hash AND used_at IS NULL AND expires_at > now()
                RETURNING user_id INTO uid;
              IF uid IS NULL THEN
                RETURN NULL;
              END IF;
              UPDATE password_resets SET used_at = now() WHERE user_id = uid AND used_at IS NULL;
              INSERT INTO user_credentials (user_id, email_lower, password_hash)
                SELECT u.id, lower(u.email), p_new_hash FROM users u WHERE u.id = uid
                ON CONFLICT (user_id) DO UPDATE SET password_hash = EXCLUDED.password_hash, updated_at = now();
              RETURN uid;
            END $$;

        CREATE FUNCTION set_own_password(p_new_hash text)
            RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public AS
            $$
            BEGIN
              UPDATE user_credentials SET password_hash = p_new_hash, updated_at = now()
                WHERE user_id = app_current_user();
              RETURN FOUND;
            END $$;
    """)
    fns = ["invite_lookup(text)", "create_password_reset(uuid, text, timestamptz)",
           "admin_create_password_reset(text, text, timestamptz)", "use_password_reset(text, text)",
           "set_own_password(text)"]
    op.execute("GRANT CREATE ON SCHEMA public TO app_resolver")
    for f in fns:
        op.execute(f"ALTER FUNCTION {f} OWNER TO app_resolver")
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
    op.execute("REVOKE CREATE ON SCHEMA public FROM app_resolver")
    for f in fns:
        if f.startswith("admin_"):
            op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO app_owner")
        else:
            op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO app_user")
    # app_current_user()/app_current_org() must be callable inside the functions
    op.execute("GRANT EXECUTE ON FUNCTION app_current_user(), app_current_org() TO app_resolver")


def downgrade() -> None:
    for f in ["set_own_password(text)", "use_password_reset(text, text)",
              "admin_create_password_reset(text, text, timestamptz)",
              "create_password_reset(uuid, text, timestamptz)", "invite_lookup(text)"]:
        op.execute(f"DROP FUNCTION IF EXISTS {f}")
    op.execute("DROP POLICY IF EXISTS resolver_update ON user_credentials")
    op.execute("DROP POLICY IF EXISTS resolver_insert ON user_credentials")
    op.execute("REVOKE INSERT, UPDATE ON user_credentials FROM app_resolver")
    op.execute("DROP POLICY IF EXISTS resolver_read ON users")
    op.execute("REVOKE SELECT ON users FROM app_resolver")
    op.execute("DROP POLICY IF EXISTS resolver_read ON memberships")
    op.execute("REVOKE SELECT ON memberships FROM app_resolver")
    op.execute("REVOKE SELECT (name) ON organizations FROM app_resolver")
    op.execute("DROP TABLE IF EXISTS password_resets")
    op.execute("DROP TABLE IF EXISTS org_invites")
