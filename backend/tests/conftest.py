"""
Pytest configuration and shared fixtures for DineFlow automated testing.
"""
import os
from decimal import Decimal
import pytest
from starlette.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.db.session import get_db
from app.db.base import Base
from app.models.entities import (
    BusinessProfile,
    Customer,
    MenuCategory,
    MenuItem,
    RestaurantTable,
    Staff,
    TableStatus,
    User,
    UserRole,
)
from app.models.inventory import InventoryCategory, InventoryItem, Recipe, RecipeItem
from tests.test_config import (
    TEST_DATABASE_URL,
    test_engine,
    verify_test_database_safety,
)

# Mark as test environment
os.environ["DINEFLOW_TEST_MODE"] = "1"
verify_test_database_safety(TEST_DATABASE_URL)


@pytest.fixture(scope="session", autouse=True)
def seed_core_test_database():
    """Create a deterministic core schema and synthetic records in the test DB."""
    Base.metadata.create_all(bind=test_engine)
    Session = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    with Session.begin() as db:
        if db.get(User, 1) is None:
            db.add_all([
                User(
                    id=1,
                    full_name="Test Resort Manager",
                    email="manager@test.invalid",
                    password_hash="test-only-hash",
                    role=UserRole.MANAGER,
                    business_context="RESTAURANT",
                    is_active=True,
                ),
                User(
                    id=2,
                    full_name="Test Resort Staff",
                    email="staff@test.invalid",
                    password_hash="test-only-hash",
                    role=UserRole.STAFF,
                    business_context="RESTAURANT",
                    is_active=True,
                ),
                User(
                    id=17,
                    full_name="Test Spa Manager",
                    email="spa-manager@test.invalid",
                    password_hash="test-only-hash",
                    role=UserRole.MANAGER,
                    business_context="SPA",
                    is_active=True,
                ),
            ])
            db.flush()
            db.add_all([
                Staff(user_id=1, employee_code="TEST-MGR-001", phone="9000000001", designation="Manager"),
                Staff(user_id=2, employee_code="TEST-STAFF-002", phone="9000000002", designation="Receptionist"),
                Customer(id=1, full_name="Test Guest", phone="9000000003", email="guest@test.invalid"),
                RestaurantTable(id=1, table_number="1", capacity=4, status=TableStatus.AVAILABLE, is_active=True),
                MenuCategory(id=1, name="Test Menu"),
                BusinessProfile(business_context="RESTAURANT", business_name="Test Restaurant"),
                BusinessProfile(business_context="SPA", business_name="Test Spa"),
            ])
            db.flush()
            db.add(MenuItem(category_id=1, name="Test Dish", price=100, is_available=True))
            db.flush()
            ingredient_category = InventoryCategory(name="Test Ingredients")
            db.add(ingredient_category)
            db.flush()
            ingredients = [
                InventoryItem(
                    name="Test Paneer",
                    sku="TEST-PANEER",
                    category_id=ingredient_category.id,
                    base_unit="kg",
                    current_stock=10,
                    reorder_level=1,
                    average_cost=100,
                    created_by_user_id=1,
                ),
            ]
            ingredients.extend(
                InventoryItem(
                    name=f"Test Ingredient {index}",
                    sku=f"TEST-ING-{index:02d}",
                    category_id=ingredient_category.id,
                    base_unit="kg",
                    current_stock=10,
                    reorder_level=1,
                    average_cost=10,
                    created_by_user_id=1,
                )
                for index in range(2, 11)
            )
            db.add_all(ingredients)
            db.flush()
            recipe = Recipe(menu_item_id=1, yield_servings=1, created_by_user_id=1)
            db.add(recipe)
            db.flush()
            db.add_all(
                RecipeItem(
                    recipe_id=recipe.id,
                    inventory_item_id=item.id,
                    quantity=Decimal("0.2000") if item.sku == "TEST-PANEER" else Decimal("0.1000"),
                )
                for item in ingredients
            )


@pytest.fixture(scope="session")
def client():
    """Provides a TestClient instance for the FastAPI application."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db_session():
    """
    Provides an isolated database session running within a savepoint transaction.
    Rolls back automatically at the end of the test.
    """
    connection = test_engine.connect()
    transaction = connection.begin()
    session_factory = sessionmaker(
        bind=connection,
        join_transaction_mode="create_savepoint"
    )
    session = session_factory()

    def override():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override

    try:
        yield session
    finally:
        app.dependency_overrides.clear()
        session.close()
        transaction.rollback()
        connection.close()
