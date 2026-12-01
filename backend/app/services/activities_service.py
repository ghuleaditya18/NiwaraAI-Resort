"""Business services for the Activities Management module."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from xml.sax.saxutils import escape

from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import select

from app.core.branding import APP_NAME
from app.core.date_utils import KOLKATA_TZ, get_kolkata_now
from app.db.session import SessionLocal
from app.models.activities import Activity, ActivityBooking, ActivityBookingHistory, ActivityCategory, ActivitySession
from app.models.entities import Customer, Invoice, Payment, PaymentMethod, PaymentStatus

BACKEND_ROOT = Path(__file__).resolve().parents[2]
ACTIVITY_INVOICE_PDF_DIR = BACKEND_ROOT / "private" / "activity-invoices"
logger = logging.getLogger("newaraai.activities.lifecycle")


def _booking_scheduled_end(booking: ActivityBooking) -> tuple[datetime, datetime.date]:
    """Resolve the activity end instant from its session or reserved time slot."""
    if booking.session:
        scheduled_date = booking.session.session_date
        end_time = booking.session.end_time
        start_time = booking.session.start_time
    elif booking.slot_date and booking.slot_end_time:
        scheduled_date = booking.slot_date
        end_time = booking.slot_end_time
        start_time = booking.slot_start_time
    else:
        scheduled_date = booking.booking_date
        end_time = time.max
        start_time = None

    end_at = datetime.combine(scheduled_date, end_time).replace(tzinfo=KOLKATA_TZ)
    if start_time and end_time <= start_time:
        end_at += timedelta(days=1)
    return end_at, scheduled_date


def reconcile_due_activity_bookings(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Expire past pending bookings and close completed previous-day bookings.

    Confirmed bookings remain actionable until the activity day ends. On the next
    local day, they are completed only when any activity waiver requirement is met.
    """
    current = now or get_kolkata_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=KOLKATA_TZ)
    else:
        current = current.astimezone(KOLKATA_TZ)

    bookings = db.scalars(
        select(ActivityBooking)
        .where(
            ActivityBooking.business_context == "ACTIVITY",
            ActivityBooking.is_deleted.is_(False),
            ActivityBooking.status.in_(("Pending", "Confirmed")),
        )
        .options(
            selectinload(ActivityBooking.session),
            selectinload(ActivityBooking.activity),
            selectinload(ActivityBooking.participants),
        )
        .with_for_update()
    ).all()

    cancelled = 0
    completed = 0
    completion_due = 0
    for booking in bookings:
        ends_at, scheduled_date = _booking_scheduled_end(booking)
        if ends_at > current:
            continue

        if booking.status == "Pending":
            previous_status = booking.status
            booking.status = "Cancelled"
            booking.cancellation_reason = "Automatically cancelled because the scheduled activity time passed without confirmation."
            booking.cancelled_at = current
            db.add(ActivityBookingHistory(
                booking_id=booking.id,
                action="AUTO_CANCELLED_UNCONFIRMED",
                previous_status=previous_status,
                new_status="Cancelled",
                reason=booking.cancellation_reason,
                changed_by=None,
            ))
            cancelled += 1
            continue

        activity = booking.activity or db.get(Activity, booking.activity_id)
        requires_waiver = bool(activity and activity.requires_waiver)
        waivers_complete = not requires_waiver or all(p.waiver_signed for p in booking.participants)
        invoice = db.scalar(
            select(Invoice).where(
                Invoice.source_module == "ACTIVITY",
                Invoice.source_reference_id == booking.id,
            )
        )
        payment_complete = (
            Decimal(str(booking.total_amount or 0)) <= Decimal("0.00")
            or bool(invoice and invoice.payment_status == PaymentStatus.PAID)
        )
        if scheduled_date < current.date() and waivers_complete and payment_complete:
            previous_status = booking.status
            booking.status = "Completed"
            db.add(ActivityBookingHistory(
                booking_id=booking.id,
                action="AUTO_COMPLETED_AFTER_SCHEDULE",
                previous_status=previous_status,
                new_status="Completed",
            reason="Automatically completed after the scheduled activity day; payment and required waivers were complete.",
                changed_by=None,
            ))
            completed += 1
        else:
            completion_due += 1

    # Keep the session schedule status aligned with its actual end time too.
    sessions = db.scalars(
        select(ActivitySession)
        .join(Activity, ActivitySession.activity_id == Activity.id)
        .where(
            Activity.business_context == "ACTIVITY",
            ActivitySession.status == "In Progress",
            ActivitySession.session_date <= current.date(),
        )
    ).all()
    for session in sessions:
        session_end = datetime.combine(session.session_date, session.end_time).replace(tzinfo=KOLKATA_TZ)
        if session_end <= current:
            session.status = "Completed"

    if cancelled or completed or any(
        s.status == "Completed" for s in sessions
    ):
        db.commit()
    return {"cancelled": cancelled, "completed": completed, "completion_due": completion_due}


async def activity_booking_lifecycle_worker(interval_seconds: int = 60) -> None:
    """Keep booking and session states current and enforce end-of-day transitions."""
    logger.info("Starting activity booking lifecycle worker (polling every %ds)", interval_seconds)
    while True:
        try:
            with SessionLocal() as db:
                reconcile_due_activity_bookings(db)
        except Exception:
            logger.exception("Activity booking lifecycle reconciliation failed")
        try:
            await asyncio.sleep(interval_seconds)
        except asyncio.CancelledError:
            logger.info("Activity booking lifecycle worker stopped")
            break

ACTIVITY_CATEGORY_CONFIG = [
    {"name": ActivityCategory.WATER.value, "description": "Lagoon kayaking, pool sessions, and waterfront recreation."},
    {"name": ActivityCategory.ADVENTURE.value, "description": "Mountain trails, highland trekking, and guided expeditions."},
    {"name": ActivityCategory.INDOOR.value, "description": "Wellness studio yoga, table tennis, and indoor recreation."},
    {"name": ActivityCategory.OUTDOOR.value, "description": "Tennis courts, lawn sports, and open-air grounds."},
    {"name": ActivityCategory.TOUR.value, "description": "Curated resort tours, photography walks, and sightseeing."},
    {"name": ActivityCategory.NATURE.value, "description": "Botanical walks, birding, and eco-trails."},
    {"name": ActivityCategory.KIDS.value, "description": "Junior club sessions, crafts, and supervised games."},
    {"name": ActivityCategory.SPECIAL.value, "description": "Seasonal workshops, private events, and bespoke activities."},
]

PAYMENT_METHOD_ENUM_MAP = {
    "Cash": PaymentMethod.CASH,
    "UPI": PaymentMethod.UPI,
    "Card": PaymentMethod.CARD,
    "Net Banking": PaymentMethod.NET_BANKING,
}


def money(value: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_inr(value: Decimal | float | int | str | None) -> str:
    return f"INR {money(value):,.2f}"


def sync_activity_invoice_financials(db: Session, invoice: Invoice) -> Invoice:
    """Recompute paid_amount, balance_due, and payment_status from recorded PAID payments."""
    paid_sum = sum(
        (
            money(p.amount)
            for p in invoice.payments
            if p.source_module == "ACTIVITY" and p.status == PaymentStatus.PAID
        ),
        Decimal("0.00"),
    )
    paid_sum = money(paid_sum)
    total = money(invoice.total_amount)
    balance = money(max(Decimal("0.00"), total - paid_sum))

    invoice.paid_amount = paid_sum
    invoice.balance_due = balance
    if total == Decimal("0.00") or balance == Decimal("0.00"):
        invoice.payment_status = PaymentStatus.PAID
    elif paid_sum > Decimal("0.00"):
        invoice.payment_status = PaymentStatus.PARTIALLY_PAID
    else:
        invoice.payment_status = PaymentStatus.PENDING
    db.flush()
    return invoice


def generate_activity_invoice_pdf(
    db: Session,
    invoice: Invoice,
    booking: ActivityBooking | None = None,
    output_dir: Path | None = None,
) -> Path:
    """Generate and persist a clean formatted PDF invoice for an Activity booking."""
    target_dir = output_dir or ACTIVITY_INVOICE_PDF_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = target_dir / f"{invoice.invoice_number}.pdf"

    if booking is None and invoice.source_reference_id:
        booking = (
            db.query(ActivityBooking)
            .filter(ActivityBooking.id == invoice.source_reference_id)
            .first()
        )
    customer = invoice.customer or (
        db.get(Customer, invoice.customer_id) if invoice.customer_id else None
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ActInvTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=17,
        textColor=colors.HexColor("#172033"),
        spaceAfter=4,
    )
    muted_style = ParagraphStyle(
        "ActInvMuted",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        leading=13,
    )
    section_style = ParagraphStyle(
        "ActInvSection",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10,
        textColor=colors.HexColor("#172033"),
        spaceBefore=8,
        spaceAfter=4,
    )
    right_style = ParagraphStyle(
        "ActInvRight",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#172033"),
    )
    center_muted = ParagraphStyle(
        "ActInvCenterMuted",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#64748B"),
    )

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
    )

    elements: list = []
    elements.append(Paragraph(f"{escape(APP_NAME)} — Activities Tax Invoice", title_style))
    elements.append(
        Paragraph(
            f"Invoice #: <b>{escape(invoice.invoice_number)}</b> &nbsp;|&nbsp; "
            f"Booking #: <b>{escape(booking.booking_number if booking else (invoice.source_reference_number or 'N/A'))}</b> &nbsp;|&nbsp; "
            f"Status: <b>{escape(getattr(invoice.payment_status, 'value', str(invoice.payment_status)))}</b>",
            muted_style,
        )
    )
    elements.append(
        Paragraph(
            f"Issued (IST): {get_kolkata_now().strftime('%d %b %Y, %I:%M %p')}",
            muted_style,
        )
    )
    elements.append(Spacer(1, 8))
    elements.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#E5E9F0")))
    elements.append(Spacer(1, 10))

    cust_name = customer.full_name if customer else "Guest"
    cust_phone = customer.phone if customer else "—"
    cust_email = (customer.email if customer and customer.email else "—")

    act_name = booking.activity_name_snapshot if booking else "Activity Booking"
    bk_type = booking.booking_type_snapshot if booking else "—"
    bk_date = str(booking.booking_date) if booking else "—"
    participants = str(booking.participant_count) if booking else "1"

    meta_table = Table(
        [
            [
                Paragraph(
                    f"<b>Billed To</b><br/>{escape(cust_name)}<br/>Phone: {escape(cust_phone)}<br/>Email: {escape(cust_email)}",
                    muted_style,
                ),
                Paragraph(
                    f"<b>Activity Details</b><br/>Activity: {escape(act_name)}<br/>Type: {escape(bk_type)} &nbsp;|&nbsp; Date: {escape(bk_date)}<br/>Participants: {escape(participants)}",
                    muted_style,
                ),
            ]
        ],
        colWidths=[255, 265],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#E5E9F0")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    elements.append(meta_table)
    elements.append(Spacer(1, 12))

    elements.append(Paragraph("Charges Breakdown", section_style))
    charge_rows = [
        ["Description", "Details", Paragraph("<b>Amount</b>", right_style)],
        [
            Paragraph(escape(act_name), muted_style),
            Paragraph(
                f"Pricing: {escape(booking.pricing_method if booking else 'per_person')} | Qty: {escape(participants)}",
                muted_style,
            ),
            Paragraph(format_inr(invoice.subtotal), right_style),
        ],
        [
            Paragraph("GST", muted_style),
            Paragraph(f"{money(invoice.gst_rate)}%", muted_style),
            Paragraph(format_inr(invoice.gst_amount), right_style),
        ],
        [
            Paragraph("<b>Total Amount</b>", muted_style),
            "",
            Paragraph(f"<b>{format_inr(invoice.total_amount)}</b>", right_style),
        ],
        [
            Paragraph("Paid Amount", muted_style),
            "",
            Paragraph(format_inr(invoice.paid_amount), right_style),
        ],
        [
            Paragraph("<b>Balance Due</b>", muted_style),
            "",
            Paragraph(f"<b>{format_inr(invoice.balance_due)}</b>", right_style),
        ],
    ]
    charge_table = Table(charge_rows, colWidths=[210, 190, 120])
    charge_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#101722")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 9),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E9F0")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("BACKGROUND", (0, 3), (-1, 3), colors.HexColor("#FFF7E8")),
            ]
        )
    )
    elements.append(charge_table)

    act_payments = [p for p in (invoice.payments or []) if p.source_module == "ACTIVITY"]
    if act_payments:
        elements.append(Spacer(1, 12))
        elements.append(Paragraph("Payment History", section_style))
        pay_rows = [["Paid At", "Method", "Type", "Reference", Paragraph("<b>Amount</b>", right_style)]]
        for p in act_payments:
            paid_at_str = p.paid_at.strftime("%d %b %Y %H:%M") if isinstance(p.paid_at, datetime) else "—"
            pay_rows.append(
                [
                    Paragraph(escape(paid_at_str), muted_style),
                    Paragraph(escape(getattr(p.payment_method, "value", str(p.payment_method))), muted_style),
                    Paragraph(escape(p.payment_type or "Full"), muted_style),
                    Paragraph(escape(p.reference_number or "—"), muted_style),
                    Paragraph(format_inr(p.amount), right_style),
                ]
            )
        pay_table = Table(pay_rows, colWidths=[110, 95, 75, 130, 110])
        pay_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 8.5),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E9F0")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(pay_table)

    elements.append(Spacer(1, 18))
    elements.append(
        Paragraph(
            f"Thank you for choosing {escape(APP_NAME)} Activities &amp; Recreation.",
            center_muted,
        )
    )

    doc.build(elements)

    try:
        invoice.pdf_path = str(pdf_path.relative_to(BACKEND_ROOT))
    except ValueError:
        invoice.pdf_path = str(pdf_path)
    db.flush()
    return pdf_path
