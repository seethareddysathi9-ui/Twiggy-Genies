"""
import_dataset.py — Seed the database from the official Twiggy Genie dataset.

Usage (from the backend/ directory with venv active):

    python import_dataset.py

Or with an explicit dataset path:

    python import_dataset.py --dataset-dir ../dataset

What it does:
1. Creates all tables (safe to run on an already-migrated database).
2. Imports 120 restaurants from restaurants.json.
3. Imports 3,000 dishes from dishes.json.
4. Skips records that already exist — safe to run multiple times.
5. Reports how many records were inserted vs. skipped.

It reads from JSON only (not CSV) to avoid semicolon-allergen parsing issues.
Original IDs (R001–R120, D0001–D3000) are preserved exactly.
"""

import json
import os
import sys
import argparse
from pathlib import Path

# ---------------------------------------------------------------------------
# Make sure the script can find app.db and app.models when run from backend/
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).parent))

from app.db import Base, engine, SessionLocal
from app.models import Restaurant, Dish


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> list[dict]:
    """Load a JSON file and return its contents as a list."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON array in {path}, got {type(data)}")
    return data


def _allergens_to_str(allergens) -> str:
    """
    Convert the dataset allergens field to a comma-separated string.
    The JSON field is already a list; the CSV uses semicolons — we always
    read from JSON so this just joins the list.
    """
    if not allergens:
        return ""
    if isinstance(allergens, list):
        return ",".join(str(a).strip() for a in allergens if str(a).strip())
    # Fallback: treat as a string (shouldn't happen with JSON source)
    return str(allergens).strip()


# ---------------------------------------------------------------------------
# Import functions
# ---------------------------------------------------------------------------

def import_restaurants(session, data: list[dict]) -> tuple[int, int]:
    """
    Insert restaurant records. Skip any record whose ID already exists.
    Returns (inserted, skipped).
    """
    inserted = 0
    skipped  = 0

    # Fetch all existing IDs in one query instead of one query per record
    from sqlalchemy import select
    existing_ids = set(
        row[0] for row in session.execute(select(Restaurant.id)).fetchall()
    )

    for row in data:
        rid = row.get("id")
        if not rid:
            print(f"  [WARN] Restaurant record missing 'id', skipping: {row}")
            skipped += 1
            continue

        if rid in existing_ids:
            skipped += 1
            continue

        restaurant = Restaurant(
            id          = rid,
            name        = row.get("name", ""),
            city        = row.get("city", ""),
            cuisine     = row.get("cuisine", ""),
            description = row.get("description", ""),
            lat         = row.get("lat"),
            lng         = row.get("lng"),
            rating      = row.get("rating"),
            open_hours  = row.get("open_hours"),
            is_open     = bool(row.get("is_open", True)),
            price_band  = row.get("price_band"),
        )
        session.add(restaurant)
        inserted += 1

    return inserted, skipped


def import_dishes(session, data: list[dict]) -> tuple[int, int]:
    """
    Insert dish records. Skip any record whose ID already exists.
    Returns (inserted, skipped).
    """
    inserted = 0
    skipped  = 0
    missing_restaurant = 0

    # Fetch all existing dish IDs in one query
    from sqlalchemy import select
    existing_ids = set(
        row[0] for row in session.execute(select(Dish.id)).fetchall()
    )

    for row in data:
        did = row.get("id")
        if not did:
            print(f"  [WARN] Dish record missing 'id', skipping: {row}")
            skipped += 1
            continue

        if did in existing_ids:
            skipped += 1
            continue

        restaurant_id = row.get("restaurant_id")
        if not restaurant_id:
            print(f"  [WARN] Dish {did} has no restaurant_id, skipping.")
            skipped += 1
            missing_restaurant += 1
            continue

        dish = Dish(
            id            = did,
            restaurant_id = restaurant_id,
            name          = row.get("name", ""),
            veg_type      = row.get("veg_type", "nonveg"),
            jain_friendly = bool(row.get("jain_friendly", False)),
            spice_level   = row.get("spice_level"),
            allergens     = _allergens_to_str(row.get("allergens", [])),
            price         = int(row.get("price", 0)),
            prep_minutes  = row.get("prep_minutes"),
            rating        = row.get("rating"),
        )
        session.add(dish)
        inserted += 1

    if missing_restaurant:
        print(f"  [WARN] {missing_restaurant} dishes skipped due to missing restaurant_id.")

    return inserted, skipped


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Import Twiggy Genie dataset into the database.")
    parser.add_argument(
        "--dataset-dir",
        default=None,
        help="Path to the dataset directory (default: auto-detected).",
    )
    args = parser.parse_args()

    # Locate the dataset directory
    if args.dataset_dir:
        dataset_dir = Path(args.dataset_dir).resolve()
    else:
        # Assume: script is at backend/import_dataset.py, dataset is at ../dataset/
        dataset_dir = (Path(__file__).parent.parent / "dataset").resolve()

    print(f"[import] Dataset directory: {dataset_dir}")

    restaurants_path = dataset_dir / "restaurants.json"
    dishes_path      = dataset_dir / "dishes.json"

    for p in (restaurants_path, dishes_path):
        if not p.exists():
            print(f"[ERROR] Required file not found: {p}")
            sys.exit(1)

    # Step 1: Create all tables (no-op if they already exist)
    print("[import] Creating database tables (create_all)...")
    Base.metadata.create_all(bind=engine)
    print("[import] Tables ready.")

    # Step 2: Load JSON files
    print("[import] Loading restaurants.json...")
    restaurant_data = _load_json(restaurants_path)
    print(f"         {len(restaurant_data)} records found.")

    print("[import] Loading dishes.json...")
    dish_data = _load_json(dishes_path)
    print(f"         {len(dish_data)} records found.")

    # Step 3: Import in a single transaction
    session = SessionLocal()
    try:
        print("\n[import] Importing restaurants...")
        r_inserted, r_skipped = import_restaurants(session, restaurant_data)

        print("[import] Importing dishes...")
        d_inserted, d_skipped = import_dishes(session, dish_data)

        session.commit()
        print("\n[import] Done.")
        print(f"  Restaurants: {r_inserted} inserted, {r_skipped} skipped.")
        print(f"  Dishes:      {d_inserted} inserted, {d_skipped} skipped.")

    except Exception as exc:
        session.rollback()
        print(f"\n[ERROR] Import failed, rolled back: {exc}")
        raise
    finally:
        session.close()


if __name__ == "__main__":
    main()
