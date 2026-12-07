"""follow-up tasks: a dated to-do on a customer (optionally an invoice), assigned to a team member

Revision ID: 0008
Revises: 0007
"""
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE follow_ups (
            id uuid PRIMARY KEY,
            org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            customer_id uuid NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
            invoice_id uuid REFERENCES invoices(id) ON DELETE SET NULL,
            title varchar(300) NOT NULL,
            due_date date NOT NULL,
            assigned_to uuid REFERENCES users(id) ON DELETE SET NULL,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            done_at timestamptz,
            done_by uuid REFERENCES users(id) ON DELETE SET NULL,
            done_note text
        );
        CREATE INDEX ix_follow_ups_org_open ON follow_ups (org_id, done_at, due_date);
        CREATE INDEX ix_follow_ups_org_assignee ON follow_ups (org_id, assigned_to, due_date);
        CREATE INDEX ix_follow_ups_org_customer ON follow_ups (org_id, customer_id);
        ALTER TABLE follow_ups ENABLE ROW LEVEL SECURITY;
        ALTER TABLE follow_ups FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON follow_ups
            USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
        GRANT SELECT, INSERT, UPDATE, DELETE ON follow_ups TO app_user;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS follow_ups")
