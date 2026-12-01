"""record actual SPA therapy session start time

Revision ID: f4b7d1e9c205
Revises: f3c6d8a1b2e4
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f4b7d1e9c205"
down_revision: Union[str, Sequence[str], None] = "f3c6d8a1b2e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "spa_bookings",
        sa.Column("actual_start_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Older versions allowed staff to start future appointments. Reset those
    # records to their scheduled state so they can be started on the correct day.
    op.execute(
        sa.text(
            "UPDATE spa_bookings SET status = 'Booked' "
            "WHERE booking_date > CURRENT_DATE AND status IN ('In Progress', 'Checked In')"
        )
    )


def downgrade() -> None:
    op.drop_column("spa_bookings", "actual_start_at")
