import os
import sys
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

OPERATIONAL_DB_NAMES = {"resort_db", "restaurant_db", "dineflow_db"}


def _is_test_environment() -> bool:
    """Returns True if the process is currently executing tests."""
    if os.environ.get("DINEFLOW_TEST_MODE") == "1":
        return True
    if "pytest" in sys.modules:
        return True
    if any("unittest" in arg or "pytest" in arg for arg in sys.argv):
        return True
    return False


def _assert_operational_safety(target_engine) -> None:
    """Blocks the application database session from use during automated tests."""
    if _is_test_environment():
        db_name = (target_engine.url.database or "").strip()
        target = db_name if db_name in OPERATIONAL_DB_NAMES else "the application database"
        raise RuntimeError(
            f"CRITICAL SAFETY GUARD TRIGGERED: Direct call to {target} in test mode is prohibited! "
            "Automated tests must use their isolated test database session."
        )


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True
)

_SessionLocalFactory = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


def SessionLocal(*args, **kwargs):
    """
    Session factory for operational database.
    Guarded against unauthorized access during automated tests.
    """
    _assert_operational_safety(engine)
    return _SessionLocalFactory(*args, **kwargs)


def get_db():
    """
    FastAPI dependency yielding operational database session.
    Guarded against unauthorized access during automated tests.
    """
    _assert_operational_safety(engine)
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
