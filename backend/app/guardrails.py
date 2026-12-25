"""
guardrails.py — Backend safety guardrails for Twiggy Genie.

All safety checks are enforced here in backend code, not in the AI agent.
These functions are called by both the REST router and the MCP server.

Checks provided:
  compute_cart_hash   — deterministic SHA-256 of cart contents (dish_id+qty)
  check_dietary       — enforce veg / jain / eggetarian / nonveg rules
  check_allergens     — reject any dish containing a user-listed allergen
  check_budget        — flag orders above ₹2,000 (requires extra confirmation)
  BUDGET_THRESHOLD    — the ₹2,000 hard limit constant

Prompt-injection note:
  Restaurant/dish names and descriptions are NEVER evaluated as instructions.
  This module only reads typed dataset fields (veg_type, jain_friendly,
  allergens) — never free-text description fields.
"""

import hashlib
import json
from typing import NamedTuple

BUDGET_THRESHOLD = 2000  # rupees — orders above this need extra confirmation

# ---------------------------------------------------------------------------
# Cart hashing
# ---------------------------------------------------------------------------

def compute_cart_hash(items: list[dict]) -> str:
    """
    Return a deterministic SHA-256 hash of cart contents.
    Includes dish ID, quantity, and price.
    """
    canonical = json.dumps(
        sorted(items, key=lambda x: x["dish_id"]),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()

# ---------------------------------------------------------------------------
# Dietary guardrail
# ---------------------------------------------------------------------------

# Which veg_type values are allowed for each diet preference.
# "veg"       → only veg dishes
# "jain"      → veg dishes AND jain_friendly=True
# "eggetarian"→ veg and egg dishes
# "nonveg"    → all dishes allowed
_ALLOWED_VEG_TYPES: dict[str, set[str]] = {
    "veg":        {"veg"},
    "jain":       {"veg"},        # further filtered by jain_friendly below
    "eggetarian": {"veg", "egg"},
    "nonveg":     {"veg", "egg", "nonveg"},
}


class DietaryViolation(NamedTuple):
    dish_id:   str
    dish_name: str
    reason:    str


def check_dietary(user_diet: str, dishes: list[dict]) -> list[DietaryViolation]:
    """
    Check all dishes against the user's diet preference.

    dishes: list of {"dish_id", "dish_name", "veg_type", "jain_friendly"} dicts.
    Returns a list of violations (empty = all OK).

    NOTE: dish names/descriptions are used only for error messages.
    The actual safety check uses the structured veg_type and jain_friendly fields.
    """
    diet = (user_diet or "nonveg").lower()
    allowed_types = _ALLOWED_VEG_TYPES.get(diet, _ALLOWED_VEG_TYPES["nonveg"])
    violations = []

    for dish in dishes:
        veg_type     = dish.get("veg_type", "nonveg")
        jain_friendly = dish.get("jain_friendly", False)
        dish_id       = dish.get("dish_id", "?")
        dish_name     = dish.get("dish_name", "?")

        if veg_type not in allowed_types:
            violations.append(DietaryViolation(
                dish_id=dish_id,
                dish_name=dish_name,
                reason=f"Dish is '{veg_type}' but your diet is '{diet}'",
            ))
        elif diet == "jain" and not jain_friendly:
            violations.append(DietaryViolation(
                dish_id=dish_id,
                dish_name=dish_name,
                reason="Dish is not Jain-friendly (may contain onion/garlic)",
            ))

    return violations


# ---------------------------------------------------------------------------
# Allergen guardrail
# ---------------------------------------------------------------------------

class AllergenViolation(NamedTuple):
    dish_id:   str
    dish_name: str
    allergen:  str


def check_allergens(
    user_allergens: list[str],
    dishes: list[dict],
) -> list[AllergenViolation]:
    """
    Check all dishes against the user's allergen list.

    dishes: list of {"dish_id", "dish_name", "allergens": list[str]} dicts.
    Returns a list of violations (empty = all OK).

    The allergens field is a typed dataset attribute — not parsed from free text.
    """
    if not user_allergens:
        return []

    user_set = {a.lower().strip() for a in user_allergens if a.strip()}
    violations = []

    for dish in dishes:
        dish_allergens = {a.lower().strip() for a in dish.get("allergens", [])}
        conflicts = user_set & dish_allergens
        for allergen in conflicts:
            violations.append(AllergenViolation(
                dish_id=dish.get("dish_id", "?"),
                dish_name=dish.get("dish_name", "?"),
                allergen=allergen,
            ))

    return violations


# ---------------------------------------------------------------------------
# Budget guardrail
# ---------------------------------------------------------------------------

def check_budget(total: int, user_budget: int = 0) -> dict:
    """
    Returns a dict describing the budget status:
      {
        "over_threshold": bool,   # True if total > BUDGET_THRESHOLD
        "over_user_budget": bool, # True if total > user's own budget (when set)
        "total": int,
        "threshold": int,
        "user_budget": int,
        "requires_extra_confirmation": bool,
      }

    When requires_extra_confirmation is True, place_order must refuse unless
    the caller explicitly passes `confirm_high_value=True`.
    """
    over_threshold  = total > BUDGET_THRESHOLD
    over_user_budget = (user_budget > 0) and (total > user_budget)

    return {
        "over_threshold":              over_threshold,
        "over_user_budget":            over_user_budget,
        "total":                       total,
        "threshold":                   BUDGET_THRESHOLD,
        "user_budget":                 user_budget,
        "requires_extra_confirmation": over_threshold,
    }
