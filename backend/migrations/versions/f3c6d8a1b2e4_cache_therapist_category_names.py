"""cache therapist category names in specialization field

Revision ID: f3c6d8a1b2e4
Revises: f2a94c7b18d3
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f3c6d8a1b2e4"
down_revision: Union[str, Sequence[str], None] = "f2a94c7b18d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("spa_staff", sa.Column("specialization", sa.Text(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE spa_staff AS staff SET specialization = ("
            "SELECT string_agg(category.name, '; ' ORDER BY category.name) "
            "FROM spa_staff_service_categories AS link "
            "JOIN spa_service_categories AS category ON category.id = link.category_id "
            "WHERE link.staff_id = staff.id)"
        )
    )


def downgrade() -> None:
    op.drop_column("spa_staff", "specialization")
