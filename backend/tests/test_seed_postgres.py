"""Verify complete dataset validation, classification, and idempotent PostgreSQL upserts."""

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.models import Dish, Restaurant


def test_seed_upserts_preserve_dataset_and_relationships(session_factory, monkeypatch) -> None:
    """Seed the approved JSON twice and retain expected counts and nullable facts."""
    from scripts import seed_data

    monkeypatch.setattr(seed_data, "SessionLocal", session_factory)
    seed_data.seed_database()
    seed_data.seed_database()
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert db.scalar(select(func.count()).select_from(Dish)) == 3000
        assert db.scalar(select(func.count()).select_from(Dish).where(Dish.allergens.is_(None))) == 120
        assert db.scalar(select(func.count()).select_from(Dish).where(Dish.allergens == [])) == 828
        assert db.scalar(select(func.count()).select_from(Dish).where(Dish.available.is_(False))) == 60
        orphan_count = db.scalar(
            select(func.count())
            .select_from(Dish)
            .outerjoin(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.id.is_(None))
        )
        assert orphan_count == 0
        assert all(type(price) is int and price >= 0 for price in db.scalars(select(Dish.price_inr)))
        classes = {"vegetarian": 0, "egg": 0, "non_vegetarian": 0, "unknown": 0}
        for dish in db.scalars(select(Dish)):
            food_class = (
                "unknown"
                if dish.contains_meat_or_seafood is None
                else "non_vegetarian"
                if dish.contains_meat_or_seafood
                else "egg"
                if dish.contains_egg
                else "vegetarian"
            )
            classes[food_class] += 1
        assert classes == {"vegetarian": 2436, "egg": 216, "non_vegetarian": 348, "unknown": 0}
        city_counts = dict(
            db.execute(select(Restaurant.city, func.count()).group_by(Restaurant.city)).all()
        )
        assert len(city_counts) == 6
        assert set(city_counts.values()) == {20}
        restaurants = db.scalars(select(Restaurant).options(selectinload(Restaurant.dishes))).all()
        assert sum(len(restaurant.dishes) for restaurant in restaurants) == 3000
