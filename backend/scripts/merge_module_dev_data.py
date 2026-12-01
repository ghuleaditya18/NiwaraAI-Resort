"""Merge the legacy Packages and Activities dev databases into the shared Resort DB.

This is additive and transactional. By default it performs the full merge and
rolls it back; pass --apply to commit. The source databases are never modified.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import MetaData, Table, create_engine, inspect, select, text

BACKEND = Path(__file__).resolve().parents[1]
SOURCES = {
    "packages": BACKEND / ".env.packages.local",
    "activities": BACKEND / ".env.activities.local",
}
MODULE_TABLES = {
    "packages": [
        "packages", "package_items", "package_media", "package_blackouts",
        "package_bookings", "package_booking_items", "package_booking_history",
    ],
    "activities": [
        "activities", "activity_resources", "activity_media",
        "activity_instructor_assignments", "activity_schedules", "activity_sessions",
        "activity_bookings", "activity_participants", "activity_booking_history",
        "activity_usage_logs",
    ],
}
COMMON_TABLES = ["users", "business_profiles", "customers", "staff"]


def read_database_url(path: Path) -> str:
    values = dotenv_values(path)
    value = values.get("DATABASE_URL")
    if not value:
        raise RuntimeError(f"Missing DATABASE_URL in {path.name}")
    return str(value)


def one_value(conn, table: Table, column_name: str, value):
    if column_name not in table.c or value is None:
        return None
    return conn.execute(select(table.c.id).where(table.c[column_name] == value).limit(1)).scalar_one_or_none()


def existing_common_id(conn, table: Table, name: str, row: dict, user_map: dict) -> int | None:
    if name == "users":
        return one_value(conn, table, "email", str(row.get("email") or "").lower()) or conn.execute(
            select(table.c.id).where(text("lower(email) = :email")).params(email=str(row.get("email") or "").lower()).limit(1)
        ).scalar_one_or_none()
    if name == "business_profiles":
        return one_value(conn, table, "business_context", row.get("business_context"))
    if name == "customers":
        email = str(row.get("email") or "").strip().lower()
        if email:
            match = conn.execute(
                select(table.c.id).where(text("lower(email) = :email")).params(email=email).limit(1)
            ).scalar_one_or_none()
            if match:
                return match
        phone = str(row.get("phone") or "").strip()
        full_name = str(row.get("full_name") or "").strip().lower()
        if phone and full_name:
            return conn.execute(
                select(table.c.id)
                .where(table.c.phone == phone, text("lower(full_name) = :name").params(name=full_name))
                .limit(1)
            ).scalar_one_or_none()
    if name == "staff":
        mapped_user_id = user_map.get(row.get("user_id"))
        if mapped_user_id:
            match = one_value(conn, table, "user_id", mapped_user_id)
            if match:
                return match
        employee_code = row.get("employee_code")
        if employee_code:
            return one_value(conn, table, "employee_code", employee_code)
    return None


def copy_table_rows(conn, source_conn, source_name: str, table_name: str, mappings: dict, counts: Counter):
    target_inspector = inspect(conn)
    source_inspector = inspect(source_conn)
    if table_name not in source_inspector.get_table_names() or table_name not in target_inspector.get_table_names():
        return

    source_table = Table(table_name, MetaData(), autoload_with=source_conn)
    target_table = Table(table_name, MetaData(), autoload_with=conn)
    foreign_keys = [fk for fk in target_inspector.get_foreign_keys(table_name) if len(fk["constrained_columns"]) == 1 and len(fk["referred_columns"]) == 1]

    for source_row in source_conn.execute(select(source_table)).mappings():
        row = dict(source_row)
        old_id = row.get("id")
        natural_id = None
        if table_name in {"users", "business_profiles", "customers", "staff"}:
            user_map = mappings.setdefault((source_name, "users"), {})
            natural_id = existing_common_id(conn, target_table, table_name, row, user_map)
        elif table_name == "packages":
            natural_id = conn.execute(select(target_table.c.id).where(
                target_table.c.business_context == row["business_context"],
                target_table.c.package_code == row["package_code"],
            ).limit(1)).scalar_one_or_none()
        elif table_name == "activities":
            natural_id = conn.execute(select(target_table.c.id).where(
                target_table.c.business_context == row["business_context"],
                target_table.c.activity_code == row["activity_code"],
            ).limit(1)).scalar_one_or_none()
        elif table_name in {"package_bookings", "activity_bookings"}:
            natural_id = one_value(conn, target_table, "booking_number", row.get("booking_number"))
        elif table_name == "invoices":
            natural_id = one_value(conn, target_table, "invoice_number", row.get("invoice_number"))

        if natural_id is not None:
            if old_id is not None:
                mappings.setdefault((source_name, table_name), {})[old_id] = natural_id
            counts[f"{source_name}.{table_name}.matched"] += 1
            continue

        insert_values = {key: value for key, value in row.items() if key in target_table.c and key != "id"}
        for fk in foreign_keys:
            column = fk["constrained_columns"][0]
            referred_table = fk["referred_table"]
            if column not in insert_values or insert_values[column] is None:
                continue
            ref_old_id = insert_values[column]
            ref_map = mappings.get((source_name, referred_table), {})
            if ref_old_id in ref_map:
                insert_values[column] = ref_map[ref_old_id]
            else:
                ref_target = Table(referred_table, MetaData(), autoload_with=conn)
                if one_value(conn, ref_target, fk["referred_columns"][0], ref_old_id) is None:
                    raise RuntimeError(f"Cannot map {source_name}.{table_name}.{column}={ref_old_id} to shared {referred_table} data")

        if table_name == "invoices" and insert_values.get("source_reference_id") is not None:
            source_module = str(insert_values.get("source_module") or "").upper()
            ref_table = "package_bookings" if source_module == "PACKAGE" else "activity_bookings" if source_module == "ACTIVITY" else None
            if ref_table:
                insert_values["source_reference_id"] = mappings.get((source_name, ref_table), {}).get(
                    insert_values["source_reference_id"], insert_values["source_reference_id"]
                )

        new_id = conn.execute(target_table.insert().values(**insert_values).returning(target_table.c.id)).scalar_one()
        if old_id is not None:
            mappings.setdefault((source_name, table_name), {})[old_id] = new_id
        counts[f"{source_name}.{table_name}.inserted"] += 1


def main(apply: bool) -> None:
    target_url = read_database_url(BACKEND / ".env")
    target_engine = create_engine(target_url, pool_pre_ping=True)
    source_engines = {name: create_engine(read_database_url(path), pool_pre_ping=True) for name, path in SOURCES.items()}
    mappings: dict[tuple[str, str], dict] = {}
    counts = Counter()

    try:
        with target_engine.connect() as conn:
            transaction = conn.begin()
            try:
                for table in ("packages", "package_bookings", "activities", "activity_bookings"):
                    if table in inspect(conn).get_table_names() and conn.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one():
                        raise RuntimeError(f"Shared {table} table is not empty; refusing an unsafe automatic merge.")

                for source_name, source_engine in source_engines.items():
                    with source_engine.connect() as source_conn:
                        for table in COMMON_TABLES:
                            copy_table_rows(conn, source_conn, source_name, table, mappings, counts)

                for source_name, source_engine in source_engines.items():
                    with source_engine.connect() as source_conn:
                        for table in MODULE_TABLES[source_name]:
                            copy_table_rows(conn, source_conn, source_name, table, mappings, counts)

                for source_name, source_engine in source_engines.items():
                    with source_engine.connect() as source_conn:
                        for table in ("invoices", "payments"):
                            copy_table_rows(conn, source_conn, source_name, table, mappings, counts)

                if apply:
                    transaction.commit()
                else:
                    transaction.rollback()
            except Exception:
                transaction.rollback()
                raise

        mode = "APPLIED" if apply else "DRY RUN (rolled back)"
        print(f"{mode}: shared Resort database module-data merge")
        for key, value in sorted(counts.items()):
            print(f"  {key}: {value}")
    finally:
        target_engine.dispose()
        for engine in source_engines.values():
            engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the additive merge; source databases are never modified")
    main(parser.parse_args().apply)
