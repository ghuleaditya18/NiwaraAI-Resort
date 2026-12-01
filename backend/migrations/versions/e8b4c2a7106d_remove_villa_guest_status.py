"""remove villa guest profile status

Revision ID: e8b4c2a7106d
Revises: d4a7e2c91630
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e8b4c2a7106d"
down_revision: Union[str, Sequence[str], None] = "d4a7e2c91630"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("villa_guests") as batch_op:
        batch_op.drop_column("is_active")


def downgrade() -> None:
    with op.batch_alter_table("villa_guests") as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_active",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )
