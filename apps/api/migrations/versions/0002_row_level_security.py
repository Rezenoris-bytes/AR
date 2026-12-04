"""Row-Level Security, grants for app_user, webhook resolver functions.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

APP_ROLE = "app_user"

TENANT_TABLES = (
    "org_settings",
    "org_integrations",
    "customers",
    "invoices",
    "payments",
    "reminder_rules",
    "interactions",
    "promises",
    "disputes",
    "imports",
    "audit_logs",
)
ALL_RLS_TABLES = ("organizations", "users", "memberships", *TENANT_TABLES)


def upgrade() -> None:
    # Helpers: NULL when unset/empty, so policies match nothing without context.
    op.execute(
        """
        CREATE FUNCTION app_current_org() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT NULLIF(current_setting('app.current_org_id', true), '')::uuid $$;
        CREATE FUNCTION app_current_user() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT NULLIF(current_setting('app.current_user_id', true), '')::uuid $$;
        """
    )

    for t in ALL_RLS_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")

    # Standard tenant tables.
    for t in TENANT_TABLES:
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {t}
              USING (org_id = app_current_org())
              WITH CHECK (org_id = app_current_org())
            """
        )

    # organizations: see the current org and orgs you belong to; write only the current org.
    op.execute(
        """
        CREATE POLICY org_select ON organizations FOR SELECT USING (
          id = app_current_org()
          OR EXISTS (SELECT 1 FROM memberships m
                     WHERE m.org_id = organizations.id AND m.user_id = app_current_user())
        );
        CREATE POLICY org_insert ON organizations FOR INSERT WITH CHECK (id = app_current_org());
        CREATE POLICY org_update ON organizations FOR UPDATE
          USING (id = app_current_org()) WITH CHECK (id = app_current_org());
        """
    )

    # memberships: read your own (to pick an org) + all of the current org; write current org only.
    op.execute(
        """
        CREATE POLICY mem_select ON memberships FOR SELECT
          USING (org_id = app_current_org() OR user_id = app_current_user());
        CREATE POLICY mem_insert ON memberships FOR INSERT WITH CHECK (org_id = app_current_org());
        CREATE POLICY mem_update ON memberships FOR UPDATE
          USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
        CREATE POLICY mem_delete ON memberships FOR DELETE USING (org_id = app_current_org());
        """
    )

    # users: yourself + members of the current org. Insert/update only yourself.
    op.execute(
        """
        CREATE POLICY users_select ON users FOR SELECT USING (
          id = app_current_user()
          OR EXISTS (SELECT 1 FROM memberships m
                     WHERE m.user_id = users.id AND m.org_id = app_current_org())
        );
        CREATE POLICY users_insert ON users FOR INSERT WITH CHECK (id = app_current_user());
        CREATE POLICY users_update ON users FOR UPDATE
          USING (id = app_current_user()) WITH CHECK (id = app_current_user());
        """
    )

    # Trusted resolvers for webhooks (run before any org context exists).
    # Owned by app_resolver (SECURITY DEFINER), which may read ONLY id/org_id-type
    # columns via column grants + a policy scoped TO app_resolver. They return an org id only.
    op.execute(
        """
        GRANT USAGE ON SCHEMA public TO app_resolver;
        GRANT SELECT (id, org_id) ON invoices TO app_resolver;
        GRANT SELECT (org_id, provider, external_account_id) ON org_integrations TO app_resolver;
        CREATE POLICY resolver_read ON invoices FOR SELECT TO app_resolver USING (true);
        CREATE POLICY resolver_read ON org_integrations FOR SELECT TO app_resolver USING (true);

        CREATE FUNCTION resolve_org_by_integration(p_provider text, p_external_id text)
        RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
        $$ SELECT org_id FROM org_integrations
           WHERE provider = p_provider AND external_account_id = p_external_id $$;

        CREATE FUNCTION resolve_org_by_invoice(p_invoice_id uuid)
        RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
        $$ SELECT org_id FROM invoices WHERE id = p_invoice_id $$;

        -- ALTER OWNER needs CREATE on the schema; grant only for the duration.
        GRANT CREATE ON SCHEMA public TO app_resolver;
        ALTER FUNCTION resolve_org_by_integration(text, text) OWNER TO app_resolver;
        ALTER FUNCTION resolve_org_by_invoice(uuid) OWNER TO app_resolver;
        REVOKE CREATE ON SCHEMA public FROM app_resolver;
        REVOKE ALL ON FUNCTION resolve_org_by_integration(text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION resolve_org_by_invoice(uuid) FROM PUBLIC;
        """
    )
    op.execute(f"GRANT EXECUTE ON FUNCTION resolve_org_by_integration(text, text) TO {APP_ROLE}")
    op.execute(f"GRANT EXECUTE ON FUNCTION resolve_org_by_invoice(uuid) TO {APP_ROLE}")

    # Grants. app_user never owns anything and can't bypass RLS.
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    for t in ALL_RLS_TABLES:
        if t == "audit_logs":
            op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")  # append-only
        else:
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS resolve_org_by_invoice(uuid)")
    op.execute("DROP FUNCTION IF EXISTS resolve_org_by_integration(text, text)")
    for t in ("invoices", "org_integrations"):
        op.execute(f"DROP POLICY IF EXISTS resolver_read ON {t}")
        op.execute(f"REVOKE ALL ON {t} FROM app_resolver")
    for t in ALL_RLS_TABLES:
        op.execute(f"REVOKE ALL ON {t} FROM {APP_ROLE}")
        for pol in (
            "tenant_isolation", "org_select", "org_insert", "org_update", "mem_select",
            "mem_insert", "mem_update", "mem_delete", "users_select", "users_insert", "users_update",
        ):
            op.execute(f"DROP POLICY IF EXISTS {pol} ON {t}")
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS app_current_user()")
    op.execute("DROP FUNCTION IF EXISTS app_current_org()")
