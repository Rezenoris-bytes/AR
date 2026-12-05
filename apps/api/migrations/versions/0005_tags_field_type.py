"""custom field type 'tags' (several labels per record, stored as a JSON array)

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("ALTER TABLE custom_fields DROP CONSTRAINT type_valid")
    op.execute("ALTER TABLE custom_fields ADD CONSTRAINT type_valid "
               "CHECK (type IN ('text', 'number', 'date', 'select', 'tags'))")


def downgrade() -> None:
    op.execute("DELETE FROM custom_fields WHERE type = 'tags'")
    op.execute("ALTER TABLE custom_fields DROP CONSTRAINT type_valid")
    op.execute("ALTER TABLE custom_fields ADD CONSTRAINT type_valid "
               "CHECK (type IN ('text', 'number', 'date', 'select'))")
