"""Add soft deletion state to shared customer records.

Revision ID: c1f3a5b7d9e0
Revises: b8e4c1d90f12
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c1f3a5b7d9e0"
down_revision: Union[str, Sequence[str], None] = "b8e4c1d90f12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "customers",
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index("ix_customers_is_deleted", "customers", ["is_deleted"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_customers_is_deleted", table_name="customers")
    op.drop_column("customers", "is_deleted")
