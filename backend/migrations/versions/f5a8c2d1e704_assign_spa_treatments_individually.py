"""assign SPA treatment lines to therapists and time slots

Revision ID: f5a8c2d1e704
Revises: f4b7d1e9c205
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f5a8c2d1e704"
down_revision: Union[str, Sequence[str], None] = "f4b7d1e9c205"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "spa_bookings",
        sa.Column("discount_amount", sa.Numeric(10, 2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "spa_booking_services",
        sa.Column("staff_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "spa_booking_services",
        sa.Column("start_time", sa.Time(), nullable=True),
    )
    op.add_column(
        "spa_booking_services",
        sa.Column("end_time", sa.Time(), nullable=True),
    )
    op.create_index("ix_spa_booking_services_staff_id", "spa_booking_services", ["staff_id"])
    op.create_foreign_key(
        "fk_spa_booking_services_staff_id_spa_staff",
        "spa_booking_services",
        "spa_staff",
        ["staff_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # Preserve existing single-therapist bookings as treatment-level assignments.
    op.execute(sa.text("""
        WITH scheduled AS (
            SELECT
                item.id,
                booking.staff_id,
                (booking.start_time + (
                    COALESCE(
                        SUM(item.duration_minutes * item.quantity) OVER (
                            PARTITION BY item.booking_id
                            ORDER BY item.id
                            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                        ), 0
                    ) * INTERVAL '1 minute'
                ))::time AS item_start,
                item.duration_minutes * item.quantity AS duration_minutes
            FROM spa_booking_services AS item
            JOIN spa_bookings AS booking ON booking.id = item.booking_id
        )
        UPDATE spa_booking_services AS item
        SET staff_id = scheduled.staff_id,
            start_time = scheduled.item_start,
            end_time = (scheduled.item_start + (scheduled.duration_minutes * INTERVAL '1 minute'))::time
        FROM scheduled
        WHERE item.id = scheduled.id
    """))

def downgrade() -> None:
    op.drop_constraint("fk_spa_booking_services_staff_id_spa_staff", "spa_booking_services", type_="foreignkey")
    op.drop_index("ix_spa_booking_services_staff_id", table_name="spa_booking_services")
    op.drop_column("spa_booking_services", "end_time")
    op.drop_column("spa_booking_services", "start_time")
    op.drop_column("spa_booking_services", "staff_id")
    op.drop_column("spa_bookings", "discount_amount")
