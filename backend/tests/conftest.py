"""Provide isolated PostgreSQL-only fixtures for Commerce API integration tests."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import sessionmaker

from app.main import create_app
from app.models import (
    AuthSession,
    Base,
    Cart,
    CartItem,
    City,
    Dish,
    Order,
    OrderEvent,
    OrderItem,
    OrderPreview,
    PreviewItem,
    Restaurant,
    User,
    UserProfile,
)


@pytest.fixture(scope="session")
def pg_engine() -> Iterator[Engine]:
    """Use only an explicitly named dedicated PostgreSQL test database."""
    database_url = os.environ.get("TWIGGY_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TWIGGY_TEST_DATABASE_URL is not configured for PostgreSQL integration tests.")
    url = make_url(database_url)
    if not url.database or (not url.database.endswith("_test") and "_test_" not in url.database):
        raise RuntimeError("PostgreSQL integration tests require a dedicated *_test database name.")
    engine = create_engine(database_url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def reset_pg_data(request: pytest.FixtureRequest) -> Iterator[None]:
    """Clear rows only in the explicitly guarded integration-test database."""
    if "pg_engine" not in request.fixturenames:
        yield
        return
    engine = request.getfixturevalue("pg_engine")
    with engine.begin() as connection:
        for table in (
            OrderEvent,
            OrderItem,
            Order,
            PreviewItem,
            OrderPreview,
            CartItem,
            AuthSession,
            Cart,
            UserProfile,
            User,
            Dish,
            Restaurant,
        ):
            connection.execute(delete(table.__table__))
    yield


@pytest.fixture
def session_factory(pg_engine: Engine) -> sessionmaker:
    """Provide independent request sessions for concurrent PostgreSQL tests."""
    return sessionmaker(bind=pg_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def api_client(session_factory: sessionmaker) -> Iterator[TestClient]:
    """Create the API with the test database and disable background polling."""
    application = create_app(session_factory, start_lifecycle_worker=False)
    with TestClient(application) as client:
        yield client


@pytest.fixture
def seeded_menu(session_factory: sessionmaker) -> None:
    """Insert one safe restaurant and dish for request-level integration tests."""
    from datetime import time
    from decimal import Decimal

    with session_factory.begin() as db:
        if db.get(City, "bengaluru") is None:
            db.add(
                City(
                    code="bengaluru",
                    name="Bengaluru",
                    lat=12.9716,
                    lng=77.5946,
                    timezone="Asia/Kolkata",
                )
            )
        db.add(
            Restaurant(
                id="test-restaurant",
                name="Test Kitchen",
                city="Bengaluru",
                area="Central",
                cuisines=["Indian"],
                rating=Decimal("4.5"),
                lat=12.9716,
                lng=77.5946,
                opens_at=time(0, 0),
                closes_at=time(23, 59),
                description="Untrusted fixture text must never appear in API output.",
            )
        )
        db.add(
            Dish(
                id="test-dish",
                restaurant_id="test-restaurant",
                name="Vegetable bowl",
                price_inr=2001,
                veg=True,
                contains_egg=False,
                contains_meat_or_seafood=False,
                jain_friendly=True,
                spice_level="mild",
                allergens=[],
                prep_minutes=10,
                available=True,
            )
        )
