from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.entities import RestaurantDiningSession


ACTIVE_DINING_SESSION_STATUSES = ("Open", "Bill Requested")


def new_dining_session_reference() -> str:
    return f"DS-{uuid4().hex[:10].upper()}"


def get_active_dining_session(
    db: Session,
    table_id: int,
    *,
    lock: bool = False,
) -> RestaurantDiningSession | None:
    query = db.query(RestaurantDiningSession).filter(
        RestaurantDiningSession.table_id == table_id,
        RestaurantDiningSession.status.in_(ACTIVE_DINING_SESSION_STATUSES),
    )
    if lock:
        query = query.with_for_update()
    return query.order_by(RestaurantDiningSession.id.desc()).first()
