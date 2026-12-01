"""Add restaurant dining sessions and consolidated invoice snapshots.

Revision ID: a7c2f1d9e640
Revises: d1e2f3a4b5c6
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7c2f1d9e640"
down_revision: Union[str, Sequence[str], None] = "d1e2f3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "restaurant_dining_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_reference", sa.String(length=30), nullable=False),
        sa.Column("table_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("opened_by_user_id", sa.Integer(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("closed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="Open", nullable=False),
        sa.Column("guest_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["table_id"], ["restaurant_tables.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["opened_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["closed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("session_reference"),
    )
    op.create_index("ix_restaurant_dining_sessions_id", "restaurant_dining_sessions", ["id"])
    op.create_index("ix_restaurant_dining_sessions_table_id", "restaurant_dining_sessions", ["table_id"])
    op.create_index("ix_restaurant_dining_sessions_customer_id", "restaurant_dining_sessions", ["customer_id"])
    op.create_index(
        "uq_restaurant_dining_sessions_active_table",
        "restaurant_dining_sessions",
        ["table_id"],
        unique=True,
        sqlite_where=sa.text("status IN ('Open', 'Bill Requested')"),
        postgresql_where=sa.text("status IN ('Open', 'Bill Requested')"),
    )

    op.add_column("orders", sa.Column("dining_session_id", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("client_request_id", sa.String(length=64), nullable=True))
    op.create_index("ix_orders_client_request_id", "orders", ["client_request_id"], unique=True)
    op.create_foreign_key(
        "fk_orders_dining_session_id_restaurant_dining_sessions",
        "orders",
        "restaurant_dining_sessions",
        ["dining_session_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_orders_dining_session_id", "orders", ["dining_session_id"])

    op.add_column("invoices", sa.Column("dining_session_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_invoices_dining_session_id_restaurant_dining_sessions",
        "invoices",
        "restaurant_dining_sessions",
        ["dining_session_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_invoices_dining_session_id", "invoices", ["dining_session_id"], unique=True)

    op.create_table(
        "restaurant_invoice_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("order_number", sa.String(length=30), nullable=False),
        sa.Column("item_name", sa.String(length=150), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("line_total", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_restaurant_invoice_items_id", "restaurant_invoice_items", ["id"])
    op.create_index("ix_restaurant_invoice_items_invoice_id", "restaurant_invoice_items", ["invoice_id"])
    op.create_index("ix_restaurant_invoice_items_order_id", "restaurant_invoice_items", ["order_id"])


def downgrade() -> None:
    op.drop_index("ix_restaurant_invoice_items_order_id", table_name="restaurant_invoice_items")
    op.drop_index("ix_restaurant_invoice_items_invoice_id", table_name="restaurant_invoice_items")
    op.drop_index("ix_restaurant_invoice_items_id", table_name="restaurant_invoice_items")
    op.drop_table("restaurant_invoice_items")
    op.drop_index("ix_invoices_dining_session_id", table_name="invoices")
    op.drop_constraint("fk_invoices_dining_session_id_restaurant_dining_sessions", "invoices", type_="foreignkey")
    op.drop_column("invoices", "dining_session_id")
    op.drop_index("ix_orders_dining_session_id", table_name="orders")
    op.drop_constraint("fk_orders_dining_session_id_restaurant_dining_sessions", "orders", type_="foreignkey")
    op.drop_column("orders", "dining_session_id")
    op.drop_index("ix_orders_client_request_id", table_name="orders")
    op.drop_column("orders", "client_request_id")
    op.drop_index("uq_restaurant_dining_sessions_active_table", table_name="restaurant_dining_sessions")
    op.drop_index("ix_restaurant_dining_sessions_customer_id", table_name="restaurant_dining_sessions")
    op.drop_index("ix_restaurant_dining_sessions_table_id", table_name="restaurant_dining_sessions")
    op.drop_index("ix_restaurant_dining_sessions_id", table_name="restaurant_dining_sessions")
    op.drop_table("restaurant_dining_sessions")
