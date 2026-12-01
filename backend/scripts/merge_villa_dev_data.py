"""Merge legacy Villa-module SQLite records into the shared Resort PostgreSQL DB.

Additive and transactional. Default execution rolls back after validation; pass
--apply to commit. The SQLite source is read-only and remains untouched.
"""
from __future__ import annotations
import argparse
from collections import Counter
from pathlib import Path
from dotenv import dotenv_values
from sqlalchemy import MetaData, Table, create_engine, inspect, select, text

BACKEND = Path(__file__).resolve().parents[1]
SOURCE_FILE = BACKEND / ".env.villas.local"
VILLA_TABLES = [
    "villa_unit_categories", "villas", "villa_services", "villa_units", "villa_guests",
    "villa_stay_bookings", "villa_seasonal_rates", "villa_unit_blocks",
    "villa_service_requests", "villa_invoices", "villa_payments",
    "villa_booking_status_history", "villa_invoice_items", "villa_payment_reversals",
    "villa_property_settings",
]
COMMON_TABLES = ["users", "business_profiles", "customers", "staff"]


def db_url(path: Path) -> str:
    value = dotenv_values(path).get("DATABASE_URL")
    if not value:
        raise RuntimeError(f"No DATABASE_URL in {path.name}")
    return str(value)


def select_id(conn, table, filters):
    query = select(table.c.id)
    for key, value in filters.items():
        query = query.where(table.c[key].is_(None) if value is None else table.c[key] == value)
    return conn.execute(query.limit(1)).scalar_one_or_none()


def remap_row(row, table_name, source_name, target_inspector, mappings):
    result = dict(row)
    for fk in target_inspector.get_foreign_keys(table_name):
        if len(fk["constrained_columns"]) != 1 or len(fk["referred_columns"]) != 1:
            continue
        column = fk["constrained_columns"][0]
        old_id = result.get(column)
        if old_id is None:
            continue
        mapped = mappings.get((source_name, fk["referred_table"]), {}).get(old_id)
        if mapped is not None:
            result[column] = mapped
    return result


def villa_match_by_units(conn, source_conn, row, target_table, source_engine, target_inspector):
    by_name = select_id(conn, target_table, {"name": row["name"]})
    if by_name is not None:
        return by_name
    source_units = Table("villa_units", MetaData(), autoload_with=source_conn)
    target_units = Table("villa_units", MetaData(), autoload_with=conn)
    names = source_conn.execute(select(source_units.c.name).where(source_units.c.villa_id == row["id"])).scalars().all()
    if not names:
        return None
    candidates = conn.execute(
        select(target_units.c.villa_id).where(target_units.c.name.in_(names))
    ).scalars().all()
    tally = Counter(candidates)
    if not tally:
        return None
    villa_id, hits = tally.most_common(1)[0]
    return villa_id if hits >= 1 and list(tally.values()).count(hits) == 1 else None


def natural_match(conn, source_conn, source_name, table_name, row, target_table, mappings, target_inspector):
    if table_name in {"users", "customers", "staff", "business_profiles"}:
        if table_name == "users":
            return conn.execute(select(target_table.c.id).where(text("lower(email)=:email")).params(email=str(row.get("email") or "").strip().lower()).limit(1)).scalar_one_or_none()
        if table_name == "business_profiles":
            return select_id(conn, target_table, {"business_context": row.get("business_context")})
        if table_name == "customers":
            email = str(row.get("email") or "").strip().lower()
            if email:
                found = conn.execute(select(target_table.c.id).where(text("lower(email)=:email")).params(email=email).limit(1)).scalar_one_or_none()
                if found is not None:
                    return found
            phone, name = str(row.get("phone") or "").strip(), str(row.get("full_name") or "").strip().lower()
            if phone and name:
                return conn.execute(select(target_table.c.id).where(
                    target_table.c.phone == phone,
                    text("lower(full_name)=:name").params(name=name),
                ).limit(1)).scalar_one_or_none()
        if table_name == "staff":
            user_id = mappings.get((source_name, "users"), {}).get(row.get("user_id"))
            found = select_id(conn, target_table, {"user_id": user_id}) if user_id else None
            return found or select_id(conn, target_table, {"employee_code": row.get("employee_code")})

    if table_name == "villas":
        return villa_match_by_units(conn, source_conn, row, target_table, None, target_inspector)

    keys = {
        "villa_unit_categories": ("name",),
        "villa_units": ("name",),
        "villa_services": ("name",),
        "villa_guests": ("guest_reference",),
        "villa_stay_bookings": ("booking_number",),
        "villa_invoices": ("invoice_number",),
    }.get(table_name)
    if keys:
        return select_id(conn, target_table, {key: row.get(key) for key in keys})

    mapped = remap_row(row, table_name, source_name, target_inspector, mappings)
    keys = {
        "villa_seasonal_rates": ("unit_id", "name", "start_date", "end_date", "nightly_rate"),
        "villa_unit_blocks": ("unit_id", "start_date", "end_date", "block_type", "reason"),
        "villa_service_requests": ("booking_id", "service_id", "scheduled_for", "created_at"),
        "villa_booking_status_history": ("booking_id", "previous_status", "new_status", "reason", "changed_at"),
        "villa_invoice_items": ("invoice_id", "item_type", "description", "quantity", "unit_price", "total_amount", "booking_id", "service_request_id"),
        "villa_payment_reversals": ("payment_id", "invoice_id", "refund_amount", "refund_method", "refund_reference", "reason"),
    }.get(table_name)
    if table_name == "villa_payments":
        # Normalize SQLite/PostgreSQL timestamp representations before matching.
        candidates = conn.execute(select(target_table).where(
            target_table.c.invoice_id == mapped.get("invoice_id"),
            target_table.c.amount == mapped.get("amount"),
            target_table.c.method == mapped.get("method"),
            target_table.c.reference.is_(None) if mapped.get("reference") is None else target_table.c.reference == mapped.get("reference"),
        )).mappings().all()
        created = str(row.get("created_at") or "")[:19]
        return next((item["id"] for item in candidates if str(item.get("created_at") or "")[:19] == created), None)
    if table_name == "villa_property_settings":
        return conn.execute(select(target_table.c.id).limit(1)).scalar_one_or_none()
    if keys:
        return select_id(conn, target_table, {key: mapped.get(key) for key in keys})
    return None


def copy_rows(conn, source_conn, source_name, table_name, mappings, counts):
    source_tables = set(inspect(source_conn).get_table_names())
    target_inspector = inspect(conn)
    if table_name not in source_tables or table_name not in target_inspector.get_table_names():
        return
    src = Table(table_name, MetaData(), autoload_with=source_conn)
    dst = Table(table_name, MetaData(), autoload_with=conn)
    for source_row in source_conn.execute(select(src)).mappings():
        row = dict(source_row)
        old_id = row.get("id")
        found = natural_match(conn, source_conn, source_name, table_name, row, dst, mappings, target_inspector)
        if found is not None:
            if old_id is not None:
                mappings.setdefault((source_name, table_name), {})[old_id] = found
            counts[f"{table_name}.matched"] += 1
            continue
        values = remap_row(row, table_name, source_name, target_inspector, mappings)
        values = {key: value for key, value in values.items() if key in dst.c and key != "id"}
        # Older SQLite guest records have no is_active field. Target defaults handle it.
        new_id = conn.execute(dst.insert().values(**values).returning(dst.c.id)).scalar_one()
        if old_id is not None:
            mappings.setdefault((source_name, table_name), {})[old_id] = new_id
        counts[f"{table_name}.inserted"] += 1


def main(apply: bool):
    target = create_engine(db_url(BACKEND / ".env"), pool_pre_ping=True)
    source = create_engine(db_url(SOURCE_FILE), pool_pre_ping=True)
    counts = Counter()
    mappings = {}
    try:
        with target.connect() as conn, source.connect() as source_conn:
            transaction = conn.begin()
            try:
                for name in COMMON_TABLES:
                    copy_rows(conn, source_conn, "villas", name, mappings, counts)
                # Parent entities before their dependent rows.
                ordered = [
                    "villa_unit_categories", "villas", "villa_services", "villa_units", "villa_guests",
                    "villa_stay_bookings", "villa_seasonal_rates", "villa_unit_blocks", "villa_service_requests",
                    "villa_invoices", "villa_payments", "villa_booking_status_history", "villa_invoice_items",
                    "villa_payment_reversals", "villa_property_settings",
                ]
                for name in ordered:
                    copy_rows(conn, source_conn, "villas", name, mappings, counts)
                if apply:
                    transaction.commit()
                else:
                    transaction.rollback()
            except Exception:
                transaction.rollback()
                raise
        print(("APPLIED" if apply else "DRY RUN (rolled back)") + ": Villa data merge")
        for key, value in sorted(counts.items()):
            print(f"  {key}: {value}")
    finally:
        target.dispose()
        source.dispose()

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the additive merge; source SQLite file is never modified")
    main(parser.parse_args().apply)
