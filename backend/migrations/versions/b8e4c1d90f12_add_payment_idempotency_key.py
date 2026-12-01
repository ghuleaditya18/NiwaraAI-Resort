"""Add idempotency keys to payment records.

Revision ID: b8e4c1d90f12
Revises: a7c2f1d9e640
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8e4c1d90f12"
down_revision: Union[str, Sequence[str], None] = "a7c2f1d9e640"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("client_request_id", sa.String(length=64), nullable=True))
    op.create_index(
        "ix_payments_client_request_id",
        "payments",
        ["client_request_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_payments_client_request_id", table_name="payments")
    op.drop_column("payments", "client_request_id")
