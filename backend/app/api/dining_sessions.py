from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import get_current_user, require_restaurant_context, require_roles
from app.core.date_utils import get_date_range, get_kolkata_now
from app.db.session import get_db
from app.models.entities import (
    Customer,
    Invoice,
    Order,
    OrderItem,
    OrderStatus,
    OrderStatusHistory,
    Payment,
    PaymentStatus,
    RestaurantDiningSession,
    RestaurantInvoiceItem,
    RestaurantTable,
    TableStatus,
)
from app.schemas.dining_session import (
    DiningSessionBillRequest,
    DiningSessionCreate,
    DiningSessionPaymentRequest,
)
from app.services.restaurant_dining import (
    ACTIVE_DINING_SESSION_STATUSES,
    get_active_dining_session,
    new_dining_session_reference,
)


router = APIRouter(
    tags=["Restaurant Dining Sessions"],
    dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)],
)

TERMINAL_ORDER_STATUSES = (OrderStatus.COMPLETED, OrderStatus.CANCELLED)
BILLABLE_ORDER_STATUSES = (OrderStatus.SERVED, OrderStatus.COMPLETED)
PRE_BILL_STATUSES = (OrderStatus.PENDING, OrderStatus.CONFIRMED, OrderStatus.PREPARING, OrderStatus.READY)


def _session_record(db: Session, session_id: int, *, lock: bool = False):
    query = (
        db.query(RestaurantDiningSession)
        .options(
            joinedload(RestaurantDiningSession.table),
            joinedload(RestaurantDiningSession.customer),
            joinedload(RestaurantDiningSession.invoice),
            selectinload(RestaurantDiningSession.orders).selectinload(Order.items),
        )
        .filter(RestaurantDiningSession.id == session_id)
    )
    if lock:
        # Lock only the session row. The joined invoice/table/customer relations
        # are outer joins, and PostgreSQL rejects an unscoped FOR UPDATE there.
        query = query.with_for_update(of=RestaurantDiningSession)
    session = query.first()
    if session is None:
        raise HTTPException(status_code=404, detail="Dining session not found.")
    return session


def _session_view(session: RestaurantDiningSession) -> dict:
    orders = sorted(session.orders or [], key=lambda order: (order.created_at or datetime.min, order.id))
    billable = [order for order in orders if order.status in BILLABLE_ORDER_STATUSES]
    subtotal = sum(
        (item.line_total for order in billable for item in (order.items or [])),
        Decimal("0.00"),
    )
    invoice = session.invoice
    return {
        "id": session.id,
        "session_reference": session.session_reference,
        "table_id": session.table_id,
        "table_number": session.table.table_number if session.table else "",
        "customer_id": session.customer_id,
        "customer_name": session.customer.full_name if session.customer else "",
        "customer_phone": session.customer.phone if session.customer else "",
        "guest_count": session.guest_count,
        "notes": session.notes,
        "opened_by_user_id": session.opened_by_user_id,
        "opened_at": session.opened_at,
        "closed_by_user_id": session.closed_by_user_id,
        "closed_at": session.closed_at,
        "status": session.status,
        "total_orders": len(orders),
        "active_orders": sum(order.status not in TERMINAL_ORDER_STATUSES for order in orders),
        "served_orders": sum(order.status in BILLABLE_ORDER_STATUSES for order in orders),
        "session_subtotal": subtotal,
        "invoice_id": invoice.id if invoice else None,
        "invoice_number": invoice.invoice_number if invoice else None,
        "invoice_total": invoice.total_amount if invoice else None,
        "invoice_paid_amount": invoice.paid_amount if invoice else None,
        "invoice_balance_due": invoice.balance_due if invoice else None,
        "payment_status": invoice.payment_status if invoice else None,
        "orders": [
            {
                "id": order.id,
                "order_number": order.order_number,
                "status": order.status,
                "items_count": len(order.items or []),
                "subtotal": sum((item.line_total for item in order.items or []), Decimal("0.00")),
                "created_at": order.created_at,
            }
            for order in orders
        ],
    }


def _refresh_table_occupancy(db: Session, table_id: int) -> None:
    table = db.query(RestaurantTable).filter(RestaurantTable.id == table_id).first()
    if table is None:
        return

    active_session = get_active_dining_session(db, table_id)
    today_start, today_end = get_date_range("today")
    legacy_orders = db.query(Order.id).filter(
        Order.table_id == table_id,
        Order.dining_session_id.is_(None),
        Order.status.notin_(TERMINAL_ORDER_STATUSES),
    )
    if today_start is not None and today_end is not None:
        legacy_orders = legacy_orders.filter(Order.created_at >= today_start, Order.created_at <= today_end)

    expected = TableStatus.OCCUPIED if active_session or legacy_orders.first() else TableStatus.AVAILABLE
    table.status = expected


@router.post("/", status_code=201)
def open_dining_session(
    data: DiningSessionCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if db.query(Customer.id).filter(
        Customer.id == data.customer_id,
        Customer.is_deleted.is_(False),
    ).with_for_update().first() is None:
        raise HTTPException(status_code=404, detail="Customer not found.")

    table = (
        db.query(RestaurantTable)
        .filter(RestaurantTable.id == data.table_id)
        .with_for_update()
        .first()
    )
    if table is None:
        raise HTTPException(status_code=404, detail="Restaurant table not found.")
    if not table.is_active:
        raise HTTPException(status_code=409, detail="This restaurant table is inactive.")
    if data.guest_count > table.capacity:
        raise HTTPException(
            status_code=400,
            detail=f"Table {table.table_number} seats up to {table.capacity} guests. Choose a table with enough capacity.",
        )
    if get_active_dining_session(db, data.table_id, lock=True):
        raise HTTPException(status_code=409, detail="This table already has an active dining session.")

    today_start, today_end = get_date_range("today")
    legacy_orders = db.query(Order).filter(
        Order.table_id == data.table_id,
        Order.dining_session_id.is_(None),
        Order.status.notin_(TERMINAL_ORDER_STATUSES),
    )
    if today_start is not None and today_end is not None:
        legacy_orders = legacy_orders.filter(Order.created_at >= today_start, Order.created_at <= today_end)
    legacy_orders = legacy_orders.all()
    if any(order.customer_id != data.customer_id for order in legacy_orders):
        raise HTTPException(
            status_code=409,
            detail="The table has active legacy orders for another customer. Complete them before opening a new session.",
        )

    session = RestaurantDiningSession(
        session_reference=new_dining_session_reference(),
        table_id=data.table_id,
        customer_id=data.customer_id,
        opened_by_user_id=current_user.id,
        opened_at=get_kolkata_now(),
        status="Open",
        guest_count=data.guest_count,
        notes=data.notes,
    )
    db.add(session)
    try:
        db.flush()
        for order in legacy_orders:
            order.dining_session_id = session.id
        table.status = TableStatus.OCCUPIED
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This table already has an active dining session.") from exc
    return _session_view(_session_record(db, session.id))


@router.get("/active")
def list_active_dining_sessions(db: Session = Depends(get_db)):
    sessions = (
        db.query(RestaurantDiningSession)
        .filter(RestaurantDiningSession.status.in_(ACTIVE_DINING_SESSION_STATUSES))
        .order_by(RestaurantDiningSession.opened_at.desc())
        .all()
    )
    return [_session_view(_session_record(db, session.id)) for session in sessions]


@router.get("/by-table/{table_id}")
def get_active_session_for_table(table_id: int, db: Session = Depends(get_db)):
    session = get_active_dining_session(db, table_id)
    return _session_view(_session_record(db, session.id)) if session else None


@router.get("/{session_id}")
def get_dining_session(session_id: int, db: Session = Depends(get_db)):
    return _session_view(_session_record(db, session_id))


@router.post("/{session_id}/bill")
def create_dining_session_bill(
    session_id: int,
    data: DiningSessionBillRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    session = _session_record(db, session_id, lock=True)
    if session.status not in ACTIVE_DINING_SESSION_STATUSES:
        raise HTTPException(status_code=409, detail="This dining session is already closed.")
    if session.invoice:
        return {"session": _session_view(session), "invoice_id": session.invoice.id, "already_created": True}

    orders = list(session.orders or [])
    if not orders:
        raise HTTPException(status_code=400, detail="The dining session has no orders to bill.")
    pending = [order for order in orders if order.status in PRE_BILL_STATUSES]
    if pending:
        raise HTTPException(
            status_code=409,
            detail="All non-cancelled orders must be served before requesting the session bill.",
        )
    billable_orders = [order for order in orders if order.status in BILLABLE_ORDER_STATUSES]
    if not billable_orders or not any(order.items for order in billable_orders):
        raise HTTPException(status_code=400, detail="The dining session has no billable items.")

    subtotal = sum(
        (item.line_total for order in billable_orders for item in (order.items or [])),
        Decimal("0.00"),
    )
    gst_rate = data.gst_rate
    gst_amount = (subtotal * gst_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    invoice = Invoice(
        dining_session_id=session.id,
        customer_id=session.customer_id,
        source_module="RESTAURANT",
        subtotal=subtotal,
        gst_rate=gst_rate,
        gst_amount=gst_amount,
        total_amount=subtotal + gst_amount,
        paid_amount=Decimal("0.00"),
        balance_due=subtotal + gst_amount,
        payment_status=PaymentStatus.PENDING,
        notes=f"Consolidated dining session bill {session.session_reference}",
    )
    db.add(invoice)
    try:
        db.flush()
        for order in billable_orders:
            for item in order.items or []:
                db.add(RestaurantInvoiceItem(
                    invoice_id=invoice.id,
                    order_id=order.id,
                    order_number=order.order_number,
                    item_name=item.item_name,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    line_total=item.line_total,
                ))
        session.status = "Bill Requested"
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A bill already exists for this dining session.") from exc

    return {
        "session": _session_view(_session_record(db, session.id)),
        "invoice_id": invoice.id,
        "already_created": False,
    }


@router.post("/{session_id}/payments")
def pay_dining_session(
    session_id: int,
    data: DiningSessionPaymentRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    def existing_payment_result(payment: Payment):
        payment_session_id = payment.invoice.dining_session_id if payment.invoice else None
        if payment_session_id != session_id:
            raise HTTPException(status_code=409, detail="This payment request was already used for another transaction.")
        session_record = _session_record(db, session_id)
        return {
            "session": _session_view(session_record),
            "invoice_id": payment.invoice_id,
            "payment": {
                "id": payment.id,
                "amount": payment.amount,
                "payment_method": payment.payment_method,
                "status": payment.status,
                "paid_at": payment.paid_at,
            },
        }

    payment = db.query(Payment).filter(Payment.client_request_id == data.client_request_id).first()
    if payment is not None:
        return existing_payment_result(payment)

    session = _session_record(db, session_id, lock=True)
    payment = db.query(Payment).filter(Payment.client_request_id == data.client_request_id).first()
    if payment is not None:
        return existing_payment_result(payment)

    if session.status not in ACTIVE_DINING_SESSION_STATUSES:
        raise HTTPException(status_code=409, detail="This dining session is already closed.")

    orders = list(session.orders or [])
    pending_orders = [order for order in orders if order.status in PRE_BILL_STATUSES]
    if pending_orders:
        raise HTTPException(
            status_code=409,
            detail="All orders in the dining session must be served before payment can be completed.",
        )

    invoice = session.invoice
    if invoice is None:
        if session.status != "Open":
            raise HTTPException(status_code=409, detail="The dining session bill is not available for payment.")
        billable_orders = [order for order in orders if order.status in BILLABLE_ORDER_STATUSES]
        if not billable_orders or not any(order.items for order in billable_orders):
            raise HTTPException(status_code=400, detail="The dining session has no billable items.")

        subtotal = sum(
            (item.line_total for order in billable_orders for item in (order.items or [])),
            Decimal("0.00"),
        )
        gst_amount = (subtotal * data.gst_rate / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        invoice = Invoice(
            dining_session_id=session.id,
            customer_id=session.customer_id,
            source_module="RESTAURANT",
            subtotal=subtotal,
            gst_rate=data.gst_rate,
            gst_amount=gst_amount,
            total_amount=subtotal + gst_amount,
            paid_amount=Decimal("0.00"),
            balance_due=subtotal + gst_amount,
            payment_status=PaymentStatus.PENDING,
            notes=f"Consolidated dining session bill {session.session_reference}",
        )
        db.add(invoice)
        db.flush()
        session.invoice = invoice
        session.status = "Bill Requested"
        for order in billable_orders:
            for item in order.items or []:
                db.add(RestaurantInvoiceItem(
                    invoice_id=invoice.id,
                    order_id=order.id,
                    order_number=order.order_number,
                    item_name=item.item_name,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    line_total=item.line_total,
                ))

    if invoice.payment_status == PaymentStatus.PAID:
        raise HTTPException(status_code=400, detail="The dining session invoice has already been paid.")
    if db.query(Payment.id).filter(
        Payment.invoice_id == invoice.id,
        Payment.status == PaymentStatus.PENDING,
    ).first():
        raise HTTPException(
            status_code=409,
            detail="A pending payment already exists for this invoice. Open invoice details and settle it before retrying.",
        )

    paid_so_far = sum(
        (item.amount for item in invoice.payments or [] if item.status == PaymentStatus.PAID),
        Decimal("0.00"),
    )
    outstanding = max(Decimal("0.00"), invoice.total_amount - paid_so_far)
    if data.amount > outstanding:
        raise HTTPException(status_code=400, detail="Payment amount cannot exceed the outstanding session balance.")

    now = get_kolkata_now()
    payment = Payment(
        invoice_id=invoice.id,
        payment_method=data.payment_method,
        amount=data.amount,
        status=PaymentStatus.PAID,
        paid_at=now,
        reference_number=data.reference_number,
        client_request_id=data.client_request_id,
    )
    db.add(payment)
    invoice.paid_amount = min(invoice.total_amount, paid_so_far + data.amount)
    invoice.balance_due = max(Decimal("0.00"), invoice.total_amount - invoice.paid_amount)
    invoice.payment_status = (
        PaymentStatus.PAID
        if invoice.balance_due == Decimal("0.00")
        else PaymentStatus.PARTIALLY_PAID
    )

    if invoice.balance_due == Decimal("0.00"):
        session.status = "Closed"
        session.closed_at = now
        session.closed_by_user_id = current_user.id
        for order in orders:
            if order.status == OrderStatus.SERVED:
                order.status = OrderStatus.COMPLETED
                db.add(OrderStatusHistory(
                    order_id=order.id,
                    previous_status=OrderStatus.SERVED,
                    new_status=OrderStatus.COMPLETED,
                    changed_by_user_id=current_user.id,
                    note=f"Completed with paid dining session invoice {invoice.invoice_number}.",
                    changed_at=now,
                ))
        db.flush()
        _refresh_table_occupancy(db, session.table_id)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing_payment = db.query(Payment).filter(Payment.client_request_id == data.client_request_id).first()
        if existing_payment is not None:
            return existing_payment_result(existing_payment)
        raise HTTPException(status_code=409, detail="Payment could not be recorded. Refresh and try again.") from exc

    saved_payment = db.query(Payment).filter(Payment.client_request_id == data.client_request_id).first()
    return existing_payment_result(saved_payment)


@router.post("/{session_id}/close")
def close_dining_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    session = _session_record(db, session_id, lock=True)
    if session.status == "Closed":
        return _session_view(session)
    if session.status != "Bill Requested" or session.invoice is None:
        raise HTTPException(status_code=409, detail="Request and settle the dining session bill before closing the session.")
    if session.invoice.payment_status != PaymentStatus.PAID or session.invoice.balance_due > Decimal("0.00"):
        raise HTTPException(status_code=409, detail="The session bill must be fully paid before closing the table.")
    if any(order.status in PRE_BILL_STATUSES for order in session.orders or []):
        raise HTTPException(status_code=409, detail="An order is still active in the kitchen.")

    now = get_kolkata_now()
    for order in session.orders or []:
        if order.status == OrderStatus.SERVED:
            previous = order.status
            order.status = OrderStatus.COMPLETED
            db.add(OrderStatusHistory(
                order_id=order.id,
                previous_status=previous,
                new_status=OrderStatus.COMPLETED,
                changed_by_user_id=current_user.id,
                note=f"Completed with consolidated session invoice {session.invoice.invoice_number}.",
                changed_at=now,
            ))
    session.status = "Closed"
    session.closed_at = now
    session.closed_by_user_id = current_user.id
    db.flush()
    _refresh_table_occupancy(db, session.table_id)
    db.commit()
    return _session_view(_session_record(db, session.id))


@router.post("/{session_id}/cancel")
def cancel_empty_dining_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    session = _session_record(db, session_id, lock=True)
    if session.status != "Open" or session.invoice is not None:
        raise HTTPException(status_code=409, detail="Only an unbilled open session can be cancelled.")
    if any(order.status != OrderStatus.CANCELLED for order in session.orders or []):
        raise HTTPException(status_code=409, detail="Cancel every order before cancelling the dining session.")
    session.status = "Cancelled"
    session.closed_at = get_kolkata_now()
    session.closed_by_user_id = current_user.id
    db.flush()
    _refresh_table_occupancy(db, session.table_id)
    db.commit()
    return _session_view(_session_record(db, session.id))
