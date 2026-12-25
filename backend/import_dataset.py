"""
Import Twiggy Genie dataset into the database.

Usage:
    python import_dataset.py --dataset-dir ../dataset
"""

import json
import sys
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import select
from app.db import Base, engine, SessionLocal
from app.models import Restaurant, Dish


def _load_json(path: Path) -> list[dict]:
    with open(path, "r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON array in {path}")

    return data


def _allergens_to_str(allergens) -> str:
    if not allergens:
        return ""

    if isinstance(allergens, list):
        return ",".join(
            str(item).strip()
            for item in allergens
            if str(item).strip()
        )

    return str(allergens).strip()


def import_restaurants(data: list[dict]) -> tuple[int, int]:
    inserted = 0
    skipped = 0

    session = SessionLocal()

    try:
        existing_ids = set(
            session.execute(
                select(Restaurant.id)
            ).scalars().all()
        )

        for row in data:
            rid = row.get("id")

            if not rid or rid in existing_ids:
                skipped += 1
                continue

            restaurant = Restaurant(
                id=rid,
                name=row.get("name", ""),
                city=row.get("city", ""),
                cuisine=row.get("cuisine", ""),
                description=row.get("description", ""),
                lat=row.get("lat"),
                lng=row.get("lng"),
                rating=row.get("rating"),
                open_hours=row.get("open_hours"),
                is_open=bool(row.get("is_open", True)),
                price_band=row.get("price_band"),
            )

            session.add(restaurant)
            existing_ids.add(rid)
            inserted += 1

        session.commit()
        print("[import] Restaurants committed.")

        return inserted, skipped

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()


def import_dishes(
    data: list[dict],
    batch_size: int = 100
) -> tuple[int, int]:

    inserted = 0
    skipped = 0
    total = len(data)

    session = SessionLocal()

    try:
        existing_ids = set(
            session.execute(
                select(Dish.id)
            ).scalars().all()
        )

        for start in range(0, total, batch_size):
            batch = data[start:start + batch_size]
            new_dishes = []

            for row in batch:
                did = row.get("id")
                restaurant_id = row.get("restaurant_id")

                if not did or did in existing_ids or not restaurant_id:
                    skipped += 1
                    continue

                dish = Dish(
                    id=did,
                    restaurant_id=restaurant_id,
                    name=row.get("name", ""),
                    veg_type=row.get("veg_type", "nonveg"),
                    jain_friendly=bool(
                        row.get("jain_friendly", False)
                    ),
                    spice_level=row.get("spice_level"),
                    allergens=_allergens_to_str(
                        row.get("allergens", [])
                    ),
                    price=int(row.get("price", 0)),
                    prep_minutes=row.get("prep_minutes"),
                    rating=row.get("rating"),
                )

                new_dishes.append(dish)
                existing_ids.add(did)

            if new_dishes:
                session.add_all(new_dishes)
                session.commit()
                inserted += len(new_dishes)

            processed = min(start + batch_size, total)

            print(
                f"[import] Progress: {processed}/{total} "
                f"| Inserted: {inserted} "
                f"| Skipped: {skipped}"
            )

        return inserted, skipped

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()


def main():
    parser = argparse.ArgumentParser(
        description="Import Twiggy Genie dataset"
    )

    parser.add_argument(
        "--dataset-dir",
        default=None,
        help="Path to dataset directory"
    )

    args = parser.parse_args()

    if args.dataset_dir:
        dataset_dir = Path(args.dataset_dir).resolve()
    else:
        dataset_dir = (
            Path(__file__).parent.parent / "dataset"
        ).resolve()

    restaurants_path = dataset_dir / "restaurants.json"
    dishes_path = dataset_dir / "dishes.json"

    for path in (restaurants_path, dishes_path):
        if not path.exists():
            print(f"[ERROR] File not found: {path}")
            sys.exit(1)

    print("[import] Creating database tables...")
    Base.metadata.create_all(bind=engine)

    restaurant_data = _load_json(restaurants_path)
    dish_data = _load_json(dishes_path)

    print(f"[import] Restaurants in dataset: {len(restaurant_data)}")
    print(f"[import] Dishes in dataset: {len(dish_data)}")

    try:
        print("\n[import] Importing restaurants...")

        r_inserted, r_skipped = import_restaurants(
            restaurant_data
        )

        print("\n[import] Importing dishes...")

        d_inserted, d_skipped = import_dishes(
            dish_data,
            batch_size=100
        )

        print("\n===================================")
        print("[import] IMPORT COMPLETED")
        print("===================================")

        print(
            f"Restaurants: {r_inserted} inserted, "
            f"{r_skipped} skipped."
        )

        print(
            f"Dishes: {d_inserted} inserted, "
            f"{d_skipped} skipped."
        )

        print("===================================")

    except Exception as exc:
        print("\n[ERROR] Import failed.")
        print(f"Reason: {exc}")
        raise


if __name__ == "__main__":
    main()