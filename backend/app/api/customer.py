from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.db.session import get_db
from app.models.entities import (
    Customer,
    Order,
    OrderStatus,
    RestaurantDiningSession,
    User,
)
from app.api.deps import require_roles, require_restaurant_context, require_restaurant_context_image
from app.services.entity_image_service import (
    validate_image_file,
    save_or_replace_entity_image,
    get_entity_image,
    delete_entity_image,
    build_image_response,
)

from app.schemas.customer import (
    CustomerCreate,
    CustomerUpdate,
    CustomerResponse,
)

# ==========================================
# ROUTER CONFIGURATION
# ==========================================

router = APIRouter(
    tags=["Customer Management"],
)


# ==========================================
# COMMON HELPER FUNCTIONS
# ==========================================


def get_customer_record(db: Session, customer_id: int, *, lock: bool = False):
    query = db.query(Customer).filter(
        Customer.id == customer_id,
        Customer.is_deleted.is_(False),
    )
    if lock:
        query = query.with_for_update()
    customer = query.first()

    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")

    return customer


# ==========================================
# 1. CREATE CUSTOMER
# ==========================================


@router.post("/", response_model=CustomerResponse, status_code=201, dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)])
def create_customer(
    data: CustomerCreate,
    db: Session = Depends(get_db),
):

    new_customer = Customer(
        full_name=data.full_name,
        phone=data.phone,
        email=data.email,
        address=data.address,
    )

    try:

        db.add(new_customer)
        db.commit()
        db.refresh(new_customer)

        return new_customer

    except IntegrityError:

        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Customer record conflicts with existing database information.",
        )


# ==========================================
# 2. GET ALL CUSTOMERS
# ==========================================


@router.get("/", response_model=list[CustomerResponse], dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)])
def get_all_customers(
    db: Session = Depends(get_db),
):

    customers = (
        db.query(Customer)
        .filter(Customer.is_deleted.is_(False))
        .order_by(Customer.id.desc())
        .all()
    )

    return customers


# ==========================================
# 3. GET SINGLE CUSTOMER
# ==========================================


@router.get("/{customer_id}", response_model=CustomerResponse, dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)])
def get_customer(
    customer_id: int,
    db: Session = Depends(get_db),
):

    return get_customer_record(db, customer_id)


# ==========================================
# 4. UPDATE CUSTOMER
# ==========================================


@router.patch("/{customer_id}", response_model=CustomerResponse, dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)])
def update_customer(
    customer_id: int,
    data: CustomerUpdate,
    db: Session = Depends(get_db),
):

    customer = get_customer_record(db, customer_id)

    updates = data.model_dump(exclude_unset=True)

    try:

        for field, value in updates.items():
            setattr(customer, field, value)

        db.commit()
        db.refresh(customer)

        return customer

    except IntegrityError:

        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Customer update conflicts with existing database information.",
        )


# ==========================================
# 5. DELETE CUSTOMER
# ==========================================


@router.delete("/{customer_id}", dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)])
def delete_customer(
    customer_id: int,
    db: Session = Depends(get_db),
):

    customer = get_customer_record(db, customer_id, lock=True)
    active_order = db.query(Order.id).filter(
        Order.customer_id == customer.id,
        Order.status.notin_([OrderStatus.COMPLETED, OrderStatus.CANCELLED]),
    ).first()
    active_session = db.query(RestaurantDiningSession.id).filter(
        RestaurantDiningSession.customer_id == customer.id,
        RestaurantDiningSession.status.in_(["Open", "Bill Requested"]),
    ).first()
    if active_order or active_session:
        raise HTTPException(
            status_code=409,
            detail="Customer cannot be removed while an order or dining session is still in progress.",
        )

    # Keep transaction references intact. Remove unreferenced customer rows
    # permanently, but soft-delete records referenced by historical activity.
    has_history = False
    for table in Customer.__table__.metadata.tables.values():
        if table is Customer.__table__:
            continue
        customer_fk_columns = [
            foreign_key.parent
            for foreign_key in table.foreign_keys
            if foreign_key.column.table is Customer.__table__
            and foreign_key.column.name == "id"
        ]
        if not customer_fk_columns:
            continue
        reference_exists = db.execute(
            select(*table.primary_key.columns)
            .select_from(table)
            .where(
                or_(*(column == customer.id for column in customer_fk_columns))
            ).limit(1)
        ).first()
        if reference_exists:
            has_history = True
            break

    if has_history:
        customer.is_deleted = True
        customer.image_url = None
        db.commit()
        message = "Customer removed from active records. Historical transaction records were preserved."
    else:
        db.delete(customer)
        db.commit()
        message = "Customer deleted successfully."

    delete_entity_image(db, "restaurant_customer", customer_id, business_context="restaurant")

    return {"message": message, "removed_from_active_records": True, "history_preserved": has_history}


# ==========================================
# 6. CUSTOMER PROFILE IMAGE ENDPOINTS
# ==========================================

@router.post(
    "/{customer_id}/image",
    response_model=CustomerResponse,
    dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)],
)
async def upload_customer_image(
    customer_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    customer = get_customer_record(db, customer_id)
    image_bytes, mime_type, file_size, checksum = await validate_image_file(file)

    img_record = save_or_replace_entity_image(
        db=db,
        entity_type="restaurant_customer",
        business_context="restaurant",
        entity_id=customer.id,
        image_data=image_bytes,
        mime_type=mime_type,
        file_size=file_size,
        checksum=checksum,
    )

    v = int(img_record.updated_at.timestamp())
    customer.image_url = f"/api/customers/{customer.id}/image?v={v}"
    db.commit()
    db.refresh(customer)
    return customer


@router.get("/{customer_id}/image")
def get_customer_image_endpoint(
    customer_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_restaurant_context_image),
):
    customer = get_customer_record(db, customer_id)
    img_record = get_entity_image(db, "restaurant_customer", customer.id, business_context="restaurant")
    if not img_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer photograph not found.",
        )

    if_none_match = request.headers.get("if-none-match")
    return build_image_response(img_record, if_none_match)


@router.delete(
    "/{customer_id}/image",
    response_model=CustomerResponse,
    dependencies=[Depends(require_roles("MANAGER")), Depends(require_restaurant_context)],
)
def delete_customer_image_endpoint(
    customer_id: int,
    db: Session = Depends(get_db),
):
    customer = get_customer_record(db, customer_id)
    delete_entity_image(db, "restaurant_customer", customer.id, business_context="restaurant")
    customer.image_url = None
    db.commit()
    db.refresh(customer)
    return customer
