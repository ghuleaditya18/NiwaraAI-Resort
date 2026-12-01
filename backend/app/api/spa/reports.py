import csv
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import require_roles, require_spa_context
from app.core.date_utils import KOLKATA_TZ, get_kolkata_today
from app.db.session import get_db
from app.models.spa import (
    SpaBooking,
    SpaBookingService,
    SpaBookingStatus,
    SpaCustomer,
    SpaInvoice,
    SpaPaymentStatus,
    SpaService,
    SpaStaff,
)

router = APIRouter(
    prefix="/reports",
    tags=["Spa Reports"],
    dependencies=[Depends(require_roles("MANAGER")), Depends(require_spa_context)],
)

VALID_SPA_REPORT_TYPES = (
    "bookings",
    "services",
    "therapists",
    "revenue",
    "customers",
    "cancellations",
)


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _resolve_period(date_from: date | None, date_to: date | None) -> tuple[date, date, datetime, datetime]:
    today = get_kolkata_today()
    start = date_from or (today - timedelta(days=30))
    end = date_to or (today + timedelta(days=30))
    if end < start:
        raise HTTPException(status_code=422, detail="To date must be on or after From date.")
    dt_start = datetime.combine(start, time.min, tzinfo=KOLKATA_TZ)
    dt_end = datetime.combine(end, time.max, tzinfo=KOLKATA_TZ)
    return start, end, dt_start, dt_end


def _matches_search(values: list, search: str) -> bool:
    if not search:
        return True
    q = search.lower()
    return any(q in str(v or "").lower() for v in values)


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


def _compute_spa_report(
    *,
    report_type: str,
    date_from: date | None,
    date_to: date | None,
    status_filter: str,
    search: str,
    db: Session,
) -> dict:
    rtype = (report_type or "bookings").strip().lower()
    if rtype not in VALID_SPA_REPORT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported report_type '{report_type}'. Expected one of: {', '.join(VALID_SPA_REPORT_TYPES)}.",
        )

    start_d, end_d, dt_start, dt_end = _resolve_period(date_from, date_to)
    search_q = (search or "").strip()
    status_q = (status_filter or "").strip()

    bookings = (
        db.query(SpaBooking)
        .options(
            joinedload(SpaBooking.customer),
            joinedload(SpaBooking.therapist),
            selectinload(SpaBooking.booking_services),
            joinedload(SpaBooking.invoice).selectinload(SpaInvoice.payments),
        )
        .filter(SpaBooking.booking_date >= start_d, SpaBooking.booking_date <= end_d)
        .order_by(SpaBooking.booking_date.desc(), SpaBooking.start_time.desc(), SpaBooking.id.desc())
        .all()
    )

    if rtype == "bookings":
        rows = []
        booked_value = Decimal("0.00")
        completed_count = 0
        cancelled_count = 0
        for b in bookings:
            st = str(b.status or "")
            if status_q and st.lower() != status_q.lower():
                continue
            cust_name = b.customer.full_name if b.customer else "Guest"
            cust_phone = b.customer.phone if b.customer else ""
            therapist_name = b.therapist.full_name if b.therapist else "Unassigned"
            services_label = ", ".join(bs.service_name for bs in (b.booking_services or [])) or "—"
            pay_status = b.invoice.payment_status if b.invoice else "Unbilled"
            amount = _money(b.invoice.total_amount) if b.invoice else _money(b.estimated_total)
            if not _matches_search(
                [b.booking_number, cust_name, cust_phone, therapist_name, services_label, st],
                search_q,
            ):
                continue
            if st in {SpaBookingStatus.CANCELLED.value, SpaBookingStatus.NO_SHOW.value}:
                cancelled_count += 1
            else:
                booked_value = _money(booked_value + amount)
            if st == SpaBookingStatus.COMPLETED.value:
                completed_count += 1
            rows.append(
                {
                    "booking_number": b.booking_number,
                    "booking_date": b.booking_date.isoformat(),
                    "time_slot": f"{b.start_time.strftime('%H:%M')} - {b.end_time.strftime('%H:%M')}",
                    "customer_name": cust_name,
                    "customer_phone": cust_phone,
                    "therapist_name": therapist_name,
                    "services": services_label,
                    "total_amount": float(amount),
                    "payment_status": pay_status,
                    "status": st,
                }
            )
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_appointments": len(rows),
                "completed": completed_count,
                "cancelled_or_no_show": cancelled_count,
                "active_booking_value": f"₹{booked_value:,.2f}",
            },
            "columns": [
                ("booking_number", "Booking #"),
                ("booking_date", "Date"),
                ("time_slot", "Time Slot"),
                ("customer_name", "Customer"),
                ("customer_phone", "Phone"),
                ("therapist_name", "Therapist"),
                ("services", "Services"),
                ("total_amount", "Amount (INR)"),
                ("payment_status", "Payment Status"),
                ("status", "Appointment Status"),
            ],
            "items": rows,
        }

    if rtype == "services":
        services = (
            db.query(SpaService)
            .options(joinedload(SpaService.category))
            .order_by(SpaService.name.asc())
            .all()
        )
        agg: dict[int, dict] = {
            svc.id: {
                "service_name": svc.name,
                "category": svc.category.name if svc.category else "Uncategorized",
                "duration_minutes": int(svc.duration_minutes or 0),
                "price": float(_money(svc.price)),
                "availability": "Available" if svc.is_available else "Unavailable",
                "times_booked": 0,
                "quantity_sold": 0,
                "gross_revenue": Decimal("0.00"),
                "_booking_ids": set(),
            }
            for svc in services
        }
        for b in bookings:
            if b.status in {SpaBookingStatus.CANCELLED.value, SpaBookingStatus.NO_SHOW.value}:
                continue
            for bs in b.booking_services or []:
                entry = agg.get(bs.service_id)
                if entry is None:
                    entry = {
                        "service_name": bs.service_name,
                        "category": "Uncategorized",
                        "duration_minutes": int(bs.duration_minutes or 0),
                        "price": float(_money(bs.unit_price)),
                        "availability": "Archived",
                        "times_booked": 0,
                        "quantity_sold": 0,
                        "gross_revenue": Decimal("0.00"),
                        "_booking_ids": set(),
                    }
                    agg[bs.service_id] = entry
                entry["_booking_ids"].add(b.id)
                entry["quantity_sold"] += int(bs.quantity or 0)
                entry["gross_revenue"] = _money(entry["gross_revenue"] + _money(bs.subtotal))

        rows = []
        total_qty = 0
        total_rev = Decimal("0.00")
        for entry in agg.values():
            entry["times_booked"] = len(entry.pop("_booking_ids"))
            if not _matches_search([entry["service_name"], entry["category"], entry["availability"]], search_q):
                continue
            total_qty += entry["quantity_sold"]
            total_rev = _money(total_rev + Decimal(str(entry["gross_revenue"])))
            entry["gross_revenue"] = float(entry["gross_revenue"])
            rows.append(entry)
        rows.sort(key=lambda r: (-r["times_booked"], -r["gross_revenue"], r["service_name"]))
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "catalogue_services": len(rows),
                "total_sessions_booked": total_qty,
                "service_revenue": f"₹{total_rev:,.2f}",
            },
            "columns": [
                ("service_name", "Service"),
                ("category", "Category"),
                ("duration_minutes", "Duration (Min)"),
                ("price", "Price (INR)"),
                ("availability", "Availability"),
                ("times_booked", "Bookings"),
                ("quantity_sold", "Sessions Qty"),
                ("gross_revenue", "Revenue (INR)"),
            ],
            "items": rows,
        }

    if rtype == "therapists":
        staff_list = db.query(SpaStaff).order_by(SpaStaff.employee_code.asc()).all()
        by_staff: dict[int, list[SpaBooking]] = {}
        for b in bookings:
            by_staff.setdefault(b.staff_id, []).append(b)
        rows = []
        total_completed = 0
        total_rev = Decimal("0.00")
        for stf in staff_list:
            s_bookings = by_staff.get(stf.id, [])
            if not _matches_search(
                [stf.employee_code, stf.full_name, stf.designation, stf.specialization],
                search_q,
            ):
                continue
            completed = sum(1 for b in s_bookings if b.status == SpaBookingStatus.COMPLETED.value)
            cancelled = sum(
                1
                for b in s_bookings
                if b.status in {SpaBookingStatus.CANCELLED.value, SpaBookingStatus.NO_SHOW.value}
            )
            rev = _money(
                sum(
                    (
                        _money(b.invoice.total_amount) if b.invoice else _money(b.estimated_total)
                        for b in s_bookings
                        if b.status not in {SpaBookingStatus.CANCELLED.value, SpaBookingStatus.NO_SHOW.value}
                    ),
                    Decimal("0.00"),
                )
            )
            total_completed += completed
            total_rev = _money(total_rev + rev)
            rows.append(
                {
                    "employee_code": stf.employee_code,
                    "therapist_name": stf.full_name,
                    "designation": stf.designation,
                    "specialization": stf.specialization or "—",
                    "status": "Active" if stf.is_active else "Inactive",
                    "total_appointments": len(s_bookings),
                    "completed": completed,
                    "cancelled": cancelled,
                    "revenue_generated": float(rev),
                }
            )
        rows.sort(key=lambda r: (-r["total_appointments"], -r["revenue_generated"], r["therapist_name"]))
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_therapists": len(rows),
                "completed_sessions": total_completed,
                "therapist_revenue": f"₹{total_rev:,.2f}",
            },
            "columns": [
                ("employee_code", "Code"),
                ("therapist_name", "Therapist"),
                ("designation", "Designation"),
                ("specialization", "Specialization"),
                ("status", "Status"),
                ("total_appointments", "Appointments"),
                ("completed", "Completed"),
                ("cancelled", "Cancelled"),
                ("revenue_generated", "Revenue (INR)"),
            ],
            "items": rows,
        }

    if rtype == "revenue":
        invoices = (
            db.query(SpaInvoice)
            .options(
                joinedload(SpaInvoice.booking),
                joinedload(SpaInvoice.customer),
                selectinload(SpaInvoice.payments),
            )
            .filter(SpaInvoice.created_at >= dt_start, SpaInvoice.created_at <= dt_end)
            .order_by(SpaInvoice.created_at.desc(), SpaInvoice.id.desc())
            .all()
        )
        rows = []
        invoiced_total = Decimal("0.00")
        tax_total = Decimal("0.00")
        collected_total = Decimal("0.00")
        outstanding_total = Decimal("0.00")
        for inv in invoices:
            pstat = str(inv.payment_status or "")
            if status_q and pstat.lower() != status_q.lower():
                continue
            cust_name = inv.customer.full_name if inv.customer else "Guest"
            booking_num = inv.booking.booking_number if inv.booking else "—"
            if not _matches_search([inv.invoice_number, booking_num, cust_name, pstat], search_q):
                continue
            invoiced_total = _money(invoiced_total + _money(inv.total_amount))
            tax_total = _money(tax_total + _money(inv.tax_amount))
            collected_total = _money(collected_total + _money(inv.paid_amount))
            outstanding_total = _money(outstanding_total + _money(inv.balance_due))
            methods = sorted(
                {
                    p.payment_method
                    for p in (inv.payments or [])
                    if p.payment_status == SpaPaymentStatus.PAID.value
                }
            )
            rows.append(
                {
                    "invoice_number": inv.invoice_number,
                    "booking_number": booking_num,
                    "customer_name": cust_name,
                    "subtotal": float(_money(inv.subtotal)),
                    "tax_amount": float(_money(inv.tax_amount)),
                    "discount_amount": float(_money(inv.discount_amount)),
                    "total_amount": float(_money(inv.total_amount)),
                    "paid_amount": float(_money(inv.paid_amount)),
                    "balance_due": float(_money(inv.balance_due)),
                    "payment_methods": ", ".join(methods) if methods else "—",
                    "payment_status": pstat,
                }
            )
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_invoices": len(rows),
                "total_invoiced": f"₹{invoiced_total:,.2f}",
                "tax_collected": f"₹{tax_total:,.2f}",
                "net_collected": f"₹{collected_total:,.2f}",
                "outstanding_balance": f"₹{outstanding_total:,.2f}",
            },
            "columns": [
                ("invoice_number", "Invoice #"),
                ("booking_number", "Booking #"),
                ("customer_name", "Customer"),
                ("subtotal", "Subtotal (INR)"),
                ("tax_amount", "Tax (INR)"),
                ("discount_amount", "Discount (INR)"),
                ("total_amount", "Total (INR)"),
                ("paid_amount", "Paid (INR)"),
                ("balance_due", "Balance Due (INR)"),
                ("payment_methods", "Methods"),
                ("payment_status", "Payment Status"),
            ],
            "items": rows,
        }

    if rtype == "customers":
        customers = db.query(SpaCustomer).order_by(SpaCustomer.full_name.asc()).all()
        by_customer: dict[int, list[SpaBooking]] = {}
        for b in bookings:
            by_customer.setdefault(b.customer_id, []).append(b)
        rows = []
        total_spend = Decimal("0.00")
        for c in customers:
            c_bookings = by_customer.get(c.id, [])
            if not _matches_search([c.full_name, c.phone, c.email], search_q):
                continue
            completed = sum(1 for b in c_bookings if b.status == SpaBookingStatus.COMPLETED.value)
            spend = _money(
                sum(
                    (
                        _money(b.invoice.total_amount) if b.invoice else _money(b.estimated_total)
                        for b in c_bookings
                        if b.status not in {SpaBookingStatus.CANCELLED.value, SpaBookingStatus.NO_SHOW.value}
                    ),
                    Decimal("0.00"),
                )
            )
            paid = _money(
                sum((_money(b.invoice.paid_amount) if b.invoice else Decimal("0.00") for b in c_bookings), Decimal("0.00"))
            )
            total_spend = _money(total_spend + spend)
            rows.append(
                {
                    "customer_name": c.full_name,
                    "phone": c.phone,
                    "email": c.email or "—",
                    "visits_in_period": len(c_bookings),
                    "completed_visits": completed,
                    "total_booked_value": float(spend),
                    "amount_paid": float(paid),
                    "status": "Active" if c.is_active else "Inactive",
                }
            )
        rows.sort(key=lambda r: (-r["total_booked_value"], -r["visits_in_period"], r["customer_name"]))
        return {
            "report_type": rtype,
            "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
            "summary": {
                "total_customers": len(rows),
                "repeat_period_guests": sum(1 for r in rows if r["visits_in_period"] >= 2),
                "total_guest_value": f"₹{total_spend:,.2f}",
            },
            "columns": [
                ("customer_name", "Customer"),
                ("phone", "Phone"),
                ("email", "Email"),
                ("visits_in_period", "Appointments"),
                ("completed_visits", "Completed"),
                ("total_booked_value", "Booked Value (INR)"),
                ("amount_paid", "Paid (INR)"),
                ("status", "Status"),
            ],
            "items": rows,
        }

    # rtype == "cancellations"
    rows = []
    lost_val = Decimal("0.00")
    for b in bookings:
        if b.status not in {SpaBookingStatus.CANCELLED.value, SpaBookingStatus.NO_SHOW.value}:
            continue
        cust_name = b.customer.full_name if b.customer else "Guest"
        cust_phone = b.customer.phone if b.customer else ""
        therapist_name = b.therapist.full_name if b.therapist else "Unassigned"
        val = _money(b.estimated_total)
        if not _matches_search([b.booking_number, cust_name, cust_phone, therapist_name, b.notes], search_q):
            continue
        lost_val = _money(lost_val + val)
        rows.append(
            {
                "booking_number": b.booking_number,
                "booking_date": b.booking_date.isoformat(),
                "time_slot": f"{b.start_time.strftime('%H:%M')} - {b.end_time.strftime('%H:%M')}",
                "customer_name": cust_name,
                "customer_phone": cust_phone,
                "therapist_name": therapist_name,
                "estimated_total": float(val),
                "status": b.status,
                "notes": b.notes or "—",
            }
        )
    return {
        "report_type": rtype,
        "period": {"date_from": start_d.isoformat(), "date_to": end_d.isoformat()},
        "summary": {
            "cancelled_or_no_show": len(rows),
            "estimated_lost_value": f"₹{lost_val:,.2f}",
        },
        "columns": [
            ("booking_number", "Booking #"),
            ("booking_date", "Date"),
            ("time_slot", "Time Slot"),
            ("customer_name", "Customer"),
            ("customer_phone", "Phone"),
            ("therapist_name", "Therapist"),
            ("estimated_total", "Value (INR)"),
            ("status", "Status"),
            ("notes", "Notes"),
        ],
        "items": rows,
    }


@router.get("")
def get_spa_reports(
    report_type: str = Query(default="bookings"),
    date_from: date | None = None,
    date_to: date | None = None,
    status_filter: str = Query(default="", alias="status"),
    search: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
):
    data = _compute_spa_report(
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
def export_spa_report_csv(
    report_type: str = Query(default="bookings"),
    date_from: date | None = None,
    date_to: date | None = None,
    status_filter: str = Query(default="", alias="status"),
    search: str = Query(default=""),
    db: Session = Depends(get_db),
):
    data = _compute_spa_report(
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
    return _csv_streaming_response(headers, rows, f"spa-{data['report_type']}-report.csv")
