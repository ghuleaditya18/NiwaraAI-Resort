"""Restrict Villa late checkout grace to 30–60 minutes.

Revision ID: d4a7e2c91630
Revises: c1f3a5b7d9e0
"""

from typing import Sequence, Union

from alembic import op


revision: str = "d4a7e2c91630"
down_revision: Union[str, Sequence[str], None] = "c1f3a5b7d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Normalize legacy values (including previously accepted values such as 710)
    # before enforcing the tighter database constraint.
    op.execute(
        "UPDATE villa_property_settings "
        "SET late_checkout_grace_minutes = CASE "
        "WHEN late_checkout_grace_minutes < 30 THEN 30 ELSE 60 END "
        "WHERE late_checkout_grace_minutes < 30 OR late_checkout_grace_minutes > 60"
    )
    with op.batch_alter_table("villa_property_settings") as batch_op:
        batch_op.drop_constraint("ck_villa_settings_grace_nonneg", type_="check")
        batch_op.create_check_constraint(
            "ck_villa_settings_grace_30_60",
            "late_checkout_grace_minutes BETWEEN 30 AND 60",
        )


def downgrade() -> None:
    with op.batch_alter_table("villa_property_settings") as batch_op:
        batch_op.drop_constraint("ck_villa_settings_grace_30_60", type_="check")
        batch_op.create_check_constraint(
            "ck_villa_settings_grace_nonneg",
            "late_checkout_grace_minutes >= 0",
        )
