import csv
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import require_restaurant_context, require_roles
from app.core.date_utils import KOLKATA_TZ, get_kolkata_today
from app.db.session import get_db
from app.models.entities import (
    Customer,
    Invoice,
    MenuItem,
    Order,
    OrderItem,
    OrderStatus,
    PaymentStatus,
    RestaurantTable,
    Staff,
    User,
)
from app.models.inventory import InventoryItem

router = APIRouter(
    tags=["Restaurant Reports"],
    dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)],
)

VALID_REPORT_TYPES = (
    "orders",
    "menu_sales",
    "revenue",
    "tables",
    "inventory",
    "customers",
    "staff",
    "cancellations",
)


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _enum_str(value) -> str:
    return getattr(value, "value", str(value)) if value is not None else ""


def _resolve_period(
    date_from: date | None,
    date_to: date | None,
) -> tuple[date, date, datetime, datetime]:
    today = get_kolkata_today()
    start = date_from or (today - timedelta(days=30))
    end = date_to or today
    if end < start:
        raise HTTPException(status_code=422, detail="To date must be on or after From date.")
    dt_start = datetime.combine(start, time.min, tzinfo=KOLKATA_TZ)
    dt_end = datetime.combine(end, time.max, tzinfo=KOLKATA_TZ)
    return start, end, dt_start, dt_end


def _order_total(order: Order) -> Decimal:
    if order.invoice is not None:
        return _money(order.invoice.total_amount)
    return _money(sum((Decimal(str(it.line_total or 0)) for it in (order.items or [])), Decimal("0.00")))


def _paginate(items: list[dict], page: int, page_size: int) -> dict:
    total = len(items)
    total_pages = max(1, (total + page_size - 1) // page_size)
    safe_page = min(page, total_pages)
    offset = (safe_page - 1) * page_size
    return {
        "items": items[offset : offset + page_size],
        "total_records": total,
        "page": safe_page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def _csv_streaming_response(headers: list[str], rows: list[list], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _matches_search(values: list, search: str) -> bool:
    if not search:
        return True
    q = search.lower()
    return any(q in str(v or "").lower() for v in values)


def _compute_restaurant_report(
    *,
    report_type: str,
    date_from: date | None,
    date_to: date | None,
    status_filter: str,
    search: str,
    db: Session,
) -> dict:
    rtype = (report_type or "orders").strip().lower()
    if rtype not in VALID_REPORT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported report_type '{report_type}'. Expected one of: {', '.join(VALID_REPORT_TYPES)}.",
        )

    start_d, end_d, dt_start, dt_end = _resolve_period(date_from, date_to)
    search_q = (search or "").strip()
    status_q = (status_filter or "").strip()

    orders = (
        db.query(Order)
        .options(
            joinedload(Order.customer),
            joinedload(Order.table),
            joinedload(Order.created_by),
            selectinload(Order.items).joinedload(OrderItem.menu_item).joinedload(MenuItem.category),
            joinedload(Order.invoice).selectinload(Invoice.payments),
        )
        .filter(Order.created_at >= dt_start, Order.created_at <= dt_end)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .all()
    )

    if rtype == "orders":
        rows = []
        total_value = Decimal("0.00")
        completed_count = 0
        cancelled_count = 0
        for o in orders:
            st = _enum_str(o.status)
            if status_q and st.lower() != status_q.lower():
                continue
            cust_name = o.customer.full_name if o.customer else "Walk-in / Unknown"
            cust_phone = o.customer.phone if o.customer else ""
            table_num = o.table.table_number if o.table else "—"
            staff_name = o.created_by.full_name if o.created_by else "—"
            pay_status = _enum_str(o.invoice.payment_status) if o.invoice else "Unbilled"
            amount = _order_total(o)
            if not _matches_search([o.order_number, cust_name, cust_phone, table_num, staff_name, st], search_q):
                continue
            if st == OrderStatus.CANCELLED.value:
                cancelled_count += 1
            else:
                total_value = _money(total_value + amount)
            if st == OrderStatus.COMPLETED.value:
                completed_count += 1
            rows.append(
                {
                    "order_number": o.order_number,
                    "order_date": o.created_at.astimezone(KOLKATA_TZ).strftime("%Y-%m-%d %H:%M") if o.created_at else "",
                    "customer_name": cust_name,
                    "customer_phone": cust_phone,
                    "table_number": table_num,
                    "created_by": staff_name,
                    "items_count": sum(int(i.quantity or 0) for i in (o.items or [])),
                    "total_amount": float(amount),
                    "payment_status": pay_status,
                    "status": st,
                }
            )
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_orders": len(rows),
                "completed_orders": completed_count,
                "cancelled_orders": cancelled_count,
                "active_order_value": f"₹{total_value:,.2f}",
            },
            "columns": [
                ("order_number", "Order #"),
                ("order_date", "Order Date"),
                ("customer_name", "Customer"),
                ("customer_phone", "Phone"),
                ("table_number", "Table"),
                ("created_by", "Handled By"),
                ("items_count", "Items"),
                ("total_amount", "Amount (INR)"),
                ("payment_status", "Payment Status"),
                ("status", "Order Status"),
            ],
            "items": rows,
        }

    if rtype == "menu_sales":
        all_items = (
            db.query(MenuItem)
            .options(joinedload(MenuItem.category))
            .order_by(MenuItem.name.asc())
            .all()
        )
        agg: dict[int, dict] = {
            mi.id: {
                "item_name": mi.name,
                "category": mi.category.name if mi.category else "Uncategorized",
                "unit_price": float(_money(mi.price)),
                "is_available": "Available" if mi.is_available else "Unavailable",
                "quantity_sold": 0,
                "order_count": 0,
                "gross_sales": Decimal("0.00"),
                "_order_ids": set(),
            }
            for mi in all_items
        }
        for o in orders:
            if _enum_str(o.status) == OrderStatus.CANCELLED.value:
                continue
            for oi in o.items or []:
                entry = agg.get(oi.menu_item_id)
                if entry is None:
                    cat = (
                        oi.menu_item.category.name
                        if oi.menu_item and oi.menu_item.category
                        else "Uncategorized"
                    )
                    entry = {
                        "item_name": oi.item_name,
                        "category": cat,
                        "unit_price": float(_money(oi.unit_price)),
                        "is_available": "Archived",
                        "quantity_sold": 0,
                        "order_count": 0,
                        "gross_sales": Decimal("0.00"),
                        "_order_ids": set(),
                    }
                    agg[oi.menu_item_id] = entry
                entry["quantity_sold"] += int(oi.quantity or 0)
                entry["_order_ids"].add(o.id)
                entry["gross_sales"] = _money(entry["gross_sales"] + _money(oi.line_total))

        rows = []
        total_qty = 0
        total_sales = Decimal("0.00")
        for entry in agg.values():
            entry["order_count"] = len(entry.pop("_order_ids"))
            if not _matches_search([entry["item_name"], entry["category"], entry["is_available"]], search_q):
                continue
            total_qty += entry["quantity_sold"]
            total_sales = _money(total_sales + Decimal(str(entry["gross_sales"])))
            entry["gross_sales"] = float(entry["gross_sales"])
            rows.append(entry)
        rows.sort(key=lambda r: (-r["quantity_sold"], -r["gross_sales"], r["item_name"]))
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "menu_items": len(rows),
                "total_units_sold": total_qty,
                "gross_item_sales": f"₹{total_sales:,.2f}",
            },
            "columns": [
                ("item_name", "Menu Item"),
                ("category", "Category"),
                ("unit_price", "Unit Price (INR)"),
                ("is_available", "Availability"),
                ("order_count", "Orders"),
                ("quantity_sold", "Qty Sold"),
                ("gross_sales", "Gross Sales (INR)"),
            ],
            "items": rows,
        }

    if rtype == "revenue":
        invoices = (
            db.query(Invoice)
            .options(
                joinedload(Invoice.order).joinedload(Order.customer),
                joinedload(Invoice.customer),
                selectinload(Invoice.payments),
            )
            .filter(
                Invoice.source_module == "RESTAURANT",
                Invoice.created_at >= dt_start,
                Invoice.created_at <= dt_end,
            )
            .order_by(Invoice.created_at.desc(), Invoice.id.desc())
            .all()
        )
        rows = []
        invoiced_total = Decimal("0.00")
        gst_total = Decimal("0.00")
        collected_total = Decimal("0.00")
        balance_total = Decimal("0.00")
        for inv in invoices:
            pstat = _enum_str(inv.payment_status)
            if status_q and pstat.lower() != status_q.lower():
                continue
            cust = inv.customer or (inv.order.customer if inv.order else None)
            cust_name = cust.full_name if cust else "Guest"
            order_num = inv.order.order_number if inv.order else (inv.source_reference_number or "—")
            if not _matches_search([inv.invoice_number, order_num, cust_name, pstat], search_q):
                continue
            invoiced_total = _money(invoiced_total + _money(inv.total_amount))
            gst_total = _money(gst_total + _money(inv.gst_amount))
            collected_total = _money(collected_total + _money(inv.paid_amount))
            balance_total = _money(balance_total + _money(inv.balance_due))
            methods = sorted(
                {
                    _enum_str(p.payment_method)
                    for p in (inv.payments or [])
                    if _enum_str(p.status) == PaymentStatus.PAID.value
                }
            )
            rows.append(
                {
                    "invoice_number": inv.invoice_number,
                    "order_number": order_num,
                    "customer_name": cust_name,
                    "subtotal": float(_money(inv.subtotal)),
                    "gst_amount": float(_money(inv.gst_amount)),
                    "total_amount": float(_money(inv.total_amount)),
                    "paid_amount": float(_money(inv.paid_amount)),
                    "balance_due": float(_money(inv.balance_due)),
                    "payment_methods": ", ".join(methods) if methods else "—",
                    "payment_status": pstat,
                    "created_at": inv.created_at.astimezone(KOLKATA_TZ).strftime("%Y-%m-%d %H:%M") if inv.created_at else "",
                }
            )
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_invoices": len(rows),
                "total_invoiced": f"₹{invoiced_total:,.2f}",
                "total_gst": f"₹{gst_total:,.2f}",
                "revenue_collected": f"₹{collected_total:,.2f}",
                "outstanding_due": f"₹{balance_total:,.2f}",
            },
            "columns": [
                ("invoice_number", "Invoice #"),
                ("order_number", "Order #"),
                ("customer_name", "Customer"),
                ("subtotal", "Subtotal (INR)"),
                ("gst_amount", "GST (INR)"),
                ("total_amount", "Total (INR)"),
                ("paid_amount", "Paid (INR)"),
                ("balance_due", "Balance Due (INR)"),
                ("payment_methods", "Methods"),
                ("payment_status", "Payment Status"),
                ("created_at", "Issued At"),
            ],
            "items": rows,
        }

    if rtype == "tables":
        tables = db.query(RestaurantTable).order_by(RestaurantTable.table_number.asc()).all()
        by_table: dict[int, dict] = {
            t.id: {
                "table_number": t.table_number,
                "capacity": t.capacity,
                "current_status": _enum_str(t.status),
                "active_state": "Active" if t.is_active else "Inactive",
                "orders_count": 0,
                "completed_orders": 0,
                "revenue_generated": Decimal("0.00"),
            }
            for t in tables
        }
        for o in orders:
            entry = by_table.get(o.table_id)
            if not entry:
                continue
            entry["orders_count"] += 1
            st = _enum_str(o.status)
            if st == OrderStatus.COMPLETED.value:
                entry["completed_orders"] += 1
            if st != OrderStatus.CANCELLED.value:
                entry["revenue_generated"] = _money(entry["revenue_generated"] + _order_total(o))
        rows = []
        total_rev = Decimal("0.00")
        for row in by_table.values():
            if not _matches_search([row["table_number"], row["current_status"], row["active_state"]], search_q):
                continue
            total_rev = _money(total_rev + Decimal(str(row["revenue_generated"])))
            row["revenue_generated"] = float(row["revenue_generated"])
            rows.append(row)
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_tables": len(rows),
                "occupied_now": sum(1 for r in rows if r["current_status"] == "Occupied"),
                "period_orders": sum(r["orders_count"] for r in rows),
                "table_revenue": f"₹{total_rev:,.2f}",
            },
            "columns": [
                ("table_number", "Table #"),
                ("capacity", "Seats"),
                ("current_status", "Current Status"),
                ("active_state", "State"),
                ("orders_count", "Orders in Period"),
                ("completed_orders", "Completed"),
                ("revenue_generated", "Revenue (INR)"),
            ],
            "items": rows,
        }

    if rtype == "inventory":
        inv_items = (
            db.query(InventoryItem)
            .options(joinedload(InventoryItem.category))
            .filter(InventoryItem.is_archived.is_(False))
            .order_by(InventoryItem.name.asc())
            .all()
        )
        rows = []
        total_valuation = Decimal("0.00")
        low_count = 0
        out_count = 0
        for item in inv_items:
            stock = Decimal(str(item.current_stock or 0))
            reorder = Decimal(str(item.reorder_level or 0))
            avg_cost = Decimal(str(item.average_cost or 0))
            val = _money(stock * avg_cost)
            if stock <= Decimal("0"):
                stock_status = "Out of Stock"
                out_count += 1
            elif stock <= reorder:
                stock_status = "Low Stock"
                low_count += 1
            else:
                stock_status = "In Stock"
            if status_q and stock_status.lower() != status_q.lower():
                continue
            cat_name = item.category.name if item.category else "Uncategorized"
            if not _matches_search([item.name, item.sku, cat_name, stock_status], search_q):
                continue
            total_valuation = _money(total_valuation + val)
            rows.append(
                {
                    "item_name": item.name,
                    "sku": item.sku or "—",
                    "category": cat_name,
                    "base_unit": item.base_unit,
                    "current_stock": float(stock.quantize(Decimal("0.01"))),
                    "reorder_level": float(reorder.quantize(Decimal("0.01"))),
                    "average_cost": float(avg_cost.quantize(Decimal("0.01"))),
                    "stock_value": float(val),
                    "stock_status": stock_status,
                }
            )
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_skus": len(rows),
                "low_stock_items": low_count,
                "out_of_stock_items": out_count,
                "total_stock_value": f"₹{total_valuation:,.2f}",
            },
            "columns": [
                ("item_name", "Item Name"),
                ("sku", "SKU"),
                ("category", "Category"),
                ("base_unit", "Unit"),
                ("current_stock", "Current Stock"),
                ("reorder_level", "Reorder Level"),
                ("average_cost", "Avg Cost (INR)"),
                ("stock_value", "Valuation (INR)"),
                ("stock_status", "Stock Status"),
            ],
            "items": rows,
        }

    if rtype == "customers":
        customers = db.query(Customer).filter(Customer.is_deleted.is_(False)).order_by(Customer.full_name.asc()).all()
        order_map: dict[int, list[Order]] = {}
        for o in orders:
            order_map.setdefault(o.customer_id, []).append(o)
        rows = []
        total_spend = Decimal("0.00")
        for c in customers:
            c_orders = order_map.get(c.id, [])
            if not _matches_search([c.full_name, c.phone, c.email], search_q):
                continue
            spend = _money(
                sum(
                    (_order_total(o) for o in c_orders if _enum_str(o.status) != OrderStatus.CANCELLED.value),
                    Decimal("0.00"),
                )
            )
            completed = sum(1 for o in c_orders if _enum_str(o.status) == OrderStatus.COMPLETED.value)
            last_dt = c_orders[0].created_at.astimezone(KOLKATA_TZ).strftime("%Y-%m-%d") if c_orders and c_orders[0].created_at else "—"
            total_spend = _money(total_spend + spend)
            rows.append(
                {
                    "customer_name": c.full_name,
                    "phone": c.phone,
                    "email": c.email or "—",
                    "orders_in_period": len(c_orders),
                    "completed_orders": completed,
                    "period_spend": float(spend),
                    "last_order_date": last_dt,
                }
            )
        rows.sort(key=lambda r: (-r["period_spend"], -r["orders_in_period"], r["customer_name"]))
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_customers": len(rows),
                "active_in_period": sum(1 for r in rows if r["orders_in_period"] > 0),
                "customer_spend": f"₹{total_spend:,.2f}",
            },
            "columns": [
                ("customer_name", "Customer"),
                ("phone", "Phone"),
                ("email", "Email"),
                ("orders_in_period", "Orders"),
                ("completed_orders", "Completed"),
                ("period_spend", "Spend (INR)"),
                ("last_order_date", "Last Order"),
            ],
            "items": rows,
        }

    if rtype == "staff":
        staff_members = (
            db.query(Staff)
            .options(joinedload(Staff.user))
            .join(User, Staff.user_id == User.id)
            .filter(User.business_context == "RESTAURANT")
            .order_by(Staff.employee_code.asc())
            .all()
        )
        by_user: dict[int, list[Order]] = {}
        for o in orders:
            by_user.setdefault(o.created_by_user_id, []).append(o)
        rows = []
        for s in staff_members:
            u = s.user
            u_orders = by_user.get(s.user_id, [])
            if not _matches_search([s.employee_code, u.full_name if u else "", s.designation, s.phone], search_q):
                continue
            handled_val = _money(
                sum(
                    (_order_total(o) for o in u_orders if _enum_str(o.status) != OrderStatus.CANCELLED.value),
                    Decimal("0.00"),
                )
            )
            rows.append(
                {
                    "employee_code": s.employee_code,
                    "staff_name": u.full_name if u else s.employee_code,
                    "designation": s.designation,
                    "phone": s.phone,
                    "status": "Active" if (u and u.is_active) else "Inactive",
                    "orders_handled": len(u_orders),
                    "completed_orders": sum(1 for o in u_orders if _enum_str(o.status) == OrderStatus.COMPLETED.value),
                    "sales_handled": float(handled_val),
                }
            )
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_staff": len(rows),
                "active_staff": sum(1 for r in rows if r["status"] == "Active"),
                "orders_handled": sum(r["orders_handled"] for r in rows),
            },
            "columns": [
                ("employee_code", "Employee Code"),
                ("staff_name", "Staff Name"),
                ("designation", "Designation"),
                ("phone", "Phone"),
                ("status", "Status"),
                ("orders_handled", "Orders Handled"),
                ("completed_orders", "Completed"),
                ("sales_handled", "Sales Handled (INR)"),
            ],
            "items": rows,
        }

    # rtype == "cancellations"
    rows = []
    lost_val = Decimal("0.00")
    for o in orders:
        if _enum_str(o.status) != OrderStatus.CANCELLED.value:
            continue
        cust_name = o.customer.full_name if o.customer else "Walk-in / Unknown"
        table_num = o.table.table_number if o.table else "—"
        val = _order_total(o)
        if not _matches_search([o.order_number, cust_name, table_num, o.archive_reason], search_q):
            continue
        lost_val = _money(lost_val + val)
        rows.append(
            {
                "order_number": o.order_number,
                "order_date": o.created_at.astimezone(KOLKATA_TZ).strftime("%Y-%m-%d %H:%M") if o.created_at else "",
                "customer_name": cust_name,
                "table_number": table_num,
                "order_value": float(val),
                "reason": o.archive_reason or o.special_instructions or "Cancelled",
            }
        )
    return {
        "report_type": rtype,
        "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
        "summary": {
            "cancelled_orders": len(rows),
            "cancelled_value": f"₹{lost_val:,.2f}",
        },
        "columns": [
            ("order_number", "Order #"),
            ("order_date", "Order Date"),
            ("customer_name", "Customer"),
            ("table_number", "Table"),
            ("order_value", "Order Value (INR)"),
            ("reason", "Cancellation Note"),
        ],
        "items": rows,
    }


@router.get("")
def get_restaurant_reports(
    report_type: str = Query(default="orders"),
    date_from: date | None = None,
    date_to: date | None = None,
    status_filter: str = Query(default="", alias="status"),
    search: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
):
    data = _compute_restaurant_report(
        report_type=report_type,
        date_from=date_from,
        date_to=date_to,
        status_filter=status_filter,
        search=search,
        db=db,
    )
    paged = _paginate(data["items"], page, page_size)
    return {
        "report_type": data["report_type"],
        "period": data["period"],
        "summary": data["summary"],
        "columns": [{"key": k, "label": label} for k, label in data["columns"]],
        "items": paged["items"],
        "total_records": paged["total_records"],
        "page": paged["page"],
        "page_size": paged["page_size"],
        "total_pages": paged["total_pages"],
    }


@router.get("/export")
def export_restaurant_report_csv(
    report_type: str = Query(default="orders"),
    date_from: date | None = None,
    date_to: date | None = None,
    status_filter: str = Query(default="", alias="status"),
    search: str = Query(default=""),
    db: Session = Depends(get_db),
):
    data = _compute_restaurant_report(
        report_type=report_type,
        date_from=date_from,
        date_to=date_to,
        status_filter=status_filter,
        search=search,
        db=db,
    )
    cols = data["columns"]
    headers = [label for _, label in cols]
    rows = [[row.get(key) for key, _ in cols] for row in data["items"]]
    return _csv_streaming_response(headers, rows, f"restaurant-{data['report_type']}-report.csv")
