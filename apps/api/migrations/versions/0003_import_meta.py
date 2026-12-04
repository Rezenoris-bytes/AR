"""imports.meta + error_message

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("imports", sa.Column("meta", JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column("imports", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column("imports", sa.Column("created_rows", sa.Integer(), server_default="0", nullable=False))
    op.add_column("imports", sa.Column("updated_rows", sa.Integer(), server_default="0", nullable=False))


def downgrade() -> None:
    for c in ("updated_rows", "created_rows", "error_message", "meta"):
        op.drop_column("imports", c)
