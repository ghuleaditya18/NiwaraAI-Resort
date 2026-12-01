"""link spa therapists to service categories

Revision ID: f2a94c7b18d3
Revises: e8b4c2a7106d
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f2a94c7b18d3"
down_revision: Union[str, Sequence[str], None] = "e8b4c2a7106d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "spa_staff_service_categories",
        sa.Column("staff_id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["staff_id"], ["spa_staff.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["category_id"], ["spa_service_categories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("staff_id", "category_id"),
    )

    connection = op.get_bind()
    categories = connection.execute(
        sa.text("SELECT id, name FROM spa_service_categories")
    ).fetchall()
    category_by_name = {name.strip().casefold(): category_id for category_id, name in categories}
    services = connection.execute(
        sa.text("SELECT name, category_id FROM spa_services WHERE is_available = TRUE")
    ).fetchall()
    staff_rows = connection.execute(
        sa.text("SELECT id, specialization FROM spa_staff WHERE specialization IS NOT NULL")
    ).fetchall()

    for staff_id, specialization in staff_rows:
        tokens = [part.strip().casefold() for part in specialization.split(";") if part.strip()]
        matched_ids = {
            category_by_name[token]
            for token in tokens
            if token in category_by_name
        }
        for service_name, category_id in services:
            normalized_service = service_name.strip().casefold()
            if any(
                token == normalized_service
                or token in normalized_service
                or normalized_service in token
                for token in tokens
            ):
                matched_ids.add(category_id)
        for category_id in matched_ids:
            connection.execute(
                sa.text(
                    "INSERT INTO spa_staff_service_categories (staff_id, category_id) "
                    "VALUES (:staff_id, :category_id) ON CONFLICT DO NOTHING"
                ),
                {"staff_id": staff_id, "category_id": category_id},
            )

    with op.batch_alter_table("spa_staff") as batch_op:
        batch_op.drop_column("specialization")


def downgrade() -> None:
    with op.batch_alter_table("spa_staff") as batch_op:
        batch_op.add_column(sa.Column("specialization", sa.String(length=150), nullable=True))

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT staff_id, string_agg(category.name, '; ' ORDER BY category.name) "
            "FROM spa_staff_service_categories link "
            "JOIN spa_service_categories category ON category.id = link.category_id "
            "GROUP BY staff_id"
        )
    ).fetchall()
    for staff_id, specialization in rows:
        connection.execute(
            sa.text("UPDATE spa_staff SET specialization = :specialization WHERE id = :staff_id"),
            {"staff_id": staff_id, "specialization": specialization[:150]},
        )
    op.drop_table("spa_staff_service_categories")
