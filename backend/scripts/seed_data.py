import json
from pathlib import Path
from datetime import time
from decimal import Decimal

from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.database import SessionLocal
from app.models import Restaurant, Dish
from app.policies.allergens import normalize_allergens
from app.policies.classification import derive_food_class, map_meat_or_seafood_v1


# --------------------------------------------------
# 1. Locate dataset files
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"

RESTAURANTS_FILE = DATA_DIR / "restaurants.json"
DISHES_FILE = DATA_DIR / "dishes.json"


def load_json(file_path: Path):
    """Read a dataset file so its records can be validated and imported."""

    if not file_path.exists():
        raise FileNotFoundError(
            f"Dataset not found: {file_path}"
        )

    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file)


# --------------------------------------------------
# 2. Validate dataset
# --------------------------------------------------

def validate_data(restaurants, dishes):
    """Check dataset counts, IDs, and references before database writes."""

    if len(restaurants) != 120:
        raise ValueError(
            f"Expected 120 restaurants, found {len(restaurants)}"
        )

    if len(dishes) != 3000:
        raise ValueError(
            f"Expected 3000 dishes, found {len(dishes)}"
        )

    restaurant_ids = [r["id"] for r in restaurants]
    dish_ids = [d["id"] for d in dishes]

    if len(set(restaurant_ids)) != len(restaurant_ids):
        raise ValueError("Duplicate restaurant IDs found")

    if len(set(dish_ids)) != len(dish_ids):
        raise ValueError("Duplicate dish IDs found")

    restaurant_id_set = set(restaurant_ids)

    orphan_dishes = [
        dish["id"]
        for dish in dishes
        if dish["restaurant_id"] not in restaurant_id_set
    ]

    if orphan_dishes:
        raise ValueError(
            f"Orphan dishes found: {orphan_dishes[:5]}"
        )

    print("Dataset validation successful.")


# --------------------------------------------------
# 3. Transform restaurant records
# --------------------------------------------------

def prepare_restaurants(records):
    """Convert restaurant values to database types before bulk insertion."""

    prepared = []

    for record in records:
        restaurant = record.copy()

        restaurant["rating"] = Decimal(
            str(record["rating"])
        )

        restaurant["opens_at"] = time.fromisoformat(
            record["opens_at"]
        )

        restaurant["closes_at"] = time.fromisoformat(
            record["closes_at"]
        )

        prepared.append(restaurant)

    return prepared


# --------------------------------------------------
# 4. Transform dish records
# --------------------------------------------------

def prepare_dishes(records):
    """Validate source food facts and preserve allergen nulls before any writes."""

    prepared = []

    for record in records:
        dish = record.copy()

        # Preserve None and empty lists separately
        dish["allergens"] = normalize_allergens(dish["allergens"])
        dish["contains_meat_or_seafood"] = map_meat_or_seafood_v1(dish)

        prepared.append(dish)

    return prepared


# --------------------------------------------------
# 5. Insert or update records
# --------------------------------------------------

def upsert_restaurants(session, records):
    """Insert or update restaurants by ID so repeated seeds do not duplicate rows."""

    statement = pg_insert(
        Restaurant.__table__
    ).values(records)

    statement = statement.on_conflict_do_update(
        index_elements=["id"],
        set_={
            column.name: getattr(statement.excluded, column.name)
            for column in Restaurant.__table__.columns
            if column.name != "id"
        }
    )

    session.execute(statement)


def upsert_dishes(session, records):
    """Insert or update dishes by ID so repeated seeds do not duplicate rows."""

    statement = pg_insert(
        Dish.__table__
    ).values(records)

    statement = statement.on_conflict_do_update(
        index_elements=["id"],
        set_={
            column.name: getattr(statement.excluded, column.name)
            for column in Dish.__table__.columns
            if column.name != "id"
        }
    )

    session.execute(statement)


# --------------------------------------------------
# 6. Main execution
# --------------------------------------------------

def seed_database():
    """Validate and import both datasets in one transaction to prevent partial seeds."""

    print("\nLoading JSON datasets...")

    restaurants = load_json(RESTAURANTS_FILE)
    dishes = load_json(DISHES_FILE)

    print(f"Restaurants loaded: {len(restaurants)}")
    print(f"Dishes loaded: {len(dishes)}")

    validate_data(restaurants, dishes)

    restaurant_records = prepare_restaurants(restaurants)
    dish_records = prepare_dishes(dishes)
    class_counts = {"vegetarian": 0, "egg": 0, "non_vegetarian": 0, "unknown": 0}
    for dish in dish_records:
        food_class = derive_food_class(dish["contains_egg"], dish["contains_meat_or_seafood"])
        class_counts[food_class] += 1

    print("Food classification totals:")
    for food_class, count in class_counts.items():
        print(f"{food_class}: {count}")

    print("\nConnecting to PostgreSQL...")

    # One transaction for both datasets
    with SessionLocal.begin() as session:

        # Parent records first
        upsert_restaurants(
            session,
            restaurant_records
        )

        print("Restaurants imported.")

        # Child records second
        upsert_dishes(
            session,
            dish_records
        )

        print("Dishes imported.")

        restaurant_count = session.scalar(
            select(func.count()).select_from(Restaurant)
        )

        dish_count = session.scalar(
            select(func.count()).select_from(Dish)
        )

        unknown_allergens = session.scalar(
            select(func.count())
            .select_from(Dish)
            .where(Dish.allergens.is_(None))
        )

        print("\nDatabase totals:")
        print(f"Restaurants: {restaurant_count}")
        print(f"Dishes: {dish_count}")
        print(f"Unknown allergen records: {unknown_allergens}")

    print("\nDatabase seeding completed successfully.")


if __name__ == "__main__":
    seed_database()
