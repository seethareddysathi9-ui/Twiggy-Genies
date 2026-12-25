"""
Twiggy Genie - MCP-connected ordering assistant.

Deterministic conversational assistant using MCP tools.
Supports food ordering, conversation memory, clarification,
restaurant discovery, profile-aware recommendations,
cart operations and order management.
"""

import json
import os
import re
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


MCP_URL = os.getenv(
    "MCP_URL",
    f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mcp"
)

_pending_orders: dict[str, dict[str, Any]] = {}
_conversation_state: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _extract_result(result) -> Any:
    if getattr(result, "isError", False):
        return {"error": "MCP tool execution failed"}

    for item in getattr(result, "content", []):
        if hasattr(item, "text"):
            try:
                return json.loads(item.text)
            except (ValueError, TypeError):
                return {"message": item.text}

    return {"message": "Tool executed successfully"}


def _is_yes(message: str) -> bool:
    return message.strip().lower() in {
        "yes",
        "yes please",
        "confirm",
        "confirm order",
        "place order",
        "proceed",
        "go ahead",
    }


def _is_no(message: str) -> bool:
    text = message.strip().lower()

    return (
        text in {
            "no",
            "no thanks",
            "cancel",
            "don't place",
            "do not place",
            "stop",
        }
        or "cancel the checkout" in text
        or "cancel the order" in text
        or "don't place the order" in text
        or "do not place the order" in text
    )


def _extract_budget(message: str):
    match = re.search(
        r"\b(?:under|below|budget(?: of)?|less than)\s*"
        r"(?:rs\.?|inr|₹)?\s*(\d+)\b",
        message,
        re.IGNORECASE,
    )

    if not match:
        match = re.search(
            r"(?:₹|rs\.?)\s*(\d+)\b",
            message,
            re.IGNORECASE,
        )

    return int(match.group(1)) if match else None


def _extract_eta(message: str):
    match = re.search(
        r"\b(?:within|in|under|below)\s+(\d+)\s*"
        r"(?:minutes?|mins?)\b",
        message,
        re.IGNORECASE,
    )

    return int(match.group(1)) if match else None


def _extract_city(message: str):
    match = re.search(
        r"\b(?:in|at)\s+([A-Za-z]+(?:[ -][A-Za-z]+)*)",
        message,
        re.IGNORECASE,
    )

    if not match:
        return None

    city = match.group(1).strip()

    city = re.split(
        r"\b(?:under|below|within|with|and|for|budget|"
        r"that|which|near|where|offering|serving)\b",
        city,
        flags=re.IGNORECASE,
    )[0].strip()

    return city or None


def _extract_cuisine(message: str):
    cuisines = [
        "South Indian",
        "North Indian",
        "Indian",
        "Chinese",
        "Italian",
        "Mexican",
        "Japanese",
        "Thai",
        "Continental",
        "Biryani",
    ]

    lower = message.lower()

    for cuisine in cuisines:
        if cuisine.lower() in lower:
            return cuisine

    return None


def _extract_spice(message: str):
    lower = message.lower()

    if any(word in lower for word in [
        "very spicy",
        "extra spicy",
        "spiciest",
    ]):
        return 5

    if "spicy" in lower or "hot" in lower:
        return 3

    return None


def _normalise_diet(diet: str | None) -> str | None:
    if not diet:
        return None

    value = (
        diet.strip()
        .lower()
        .replace("-", "")
        .replace(" ", "")
    )

    if value in {"veg", "vegetarian"}:
        return "veg"

    if value == "jain":
        return "jain"

    if value in {"eggetarian", "egg"}:
        return "eggetarian"

    if value in {"nonveg", "nonvegetarian"}:
        return "nonveg"

    return None


def _extract_diet(message: str):
    lower = message.lower()

    if re.search(r"\bnon[- ]?veg(?:etarian)?\b", lower):
        return "nonveg"

    if re.search(r"\bjain\b", lower):
        return "jain"

    if re.search(r"\b(?:eggetarian|egg)\b", lower):
        return "eggetarian"

    if re.search(r"\b(?:veg|vegetarian)\b", lower):
        return "veg"

    return None


def _dish_allergens(dish: dict) -> set[str]:
    raw = dish.get("allergens", [])

    if isinstance(raw, str):
        values = raw.split(",")
    elif isinstance(raw, list):
        values = raw
    else:
        values = []

    return {
        str(value).strip().lower()
        for value in values
        if str(value).strip()
    }


def _safe_restaurant(restaurant: dict) -> dict:
    """
    Return only the restaurant information required by the UI.

    Dataset descriptions are intentionally excluded because
    they may contain untrusted prompt-injection text.
    """

    return {
        "id": restaurant.get("id"),
        "name": restaurant.get("name"),
        "city": restaurant.get("city"),
        "cuisine": restaurant.get("cuisine"),
        "rating": restaurant.get("rating"),
        "price_band": restaurant.get("price_band"),
        "eta_minutes": restaurant.get("eta_minutes"),
        "is_open": restaurant.get("is_open"),
    }


def _safe_menu(result: dict) -> dict:
    """
    Remove untrusted free-text descriptions from menu output.
    Preserve structured dish information needed by the UI.
    """

    if not isinstance(result, dict):
        return result

    safe_result = dict(result)
    safe_dishes = []

    for dish in result.get("dishes", []):
        if not isinstance(dish, dict):
            continue

        safe_dish = {
            key: value
            for key, value in dish.items()
            if key not in {"description", "instructions", "prompt"}
        }

        safe_dishes.append(safe_dish)

    safe_result["dishes"] = safe_dishes
    return safe_result


def _filter_menu_result(
    result: Any,
    profile: dict,
    diet: str | None = None,
    budget: int | None = None,
    min_spice: int | None = None,
) -> Any:
    """
    Filter menu recommendations using profile restrictions.

    Backend cart and checkout guardrails remain the final
    authority for accepting or rejecting a dish.
    """

    if not isinstance(result, dict):
        return result

    dishes = result.get("dishes")

    if not isinstance(dishes, list):
        return result

    profile_allergens = {
        str(value).strip().lower()
        for value in profile.get("allergens", [])
        if str(value).strip()
    }

    profile_diet = _normalise_diet(
        profile.get("diet")
    )

    effective_diet = (
        _normalise_diet(diet) or profile_diet
    )

    profile_budget = profile.get("budget", 0) or 0
    effective_budget = budget

    if effective_budget is None and profile_budget > 0:
        effective_budget = profile_budget

    filtered = []

    for dish in dishes:
        if not isinstance(dish, dict):
            continue

        if profile_allergens.intersection(
            _dish_allergens(dish)
        ):
            continue

        veg_type = str(
            dish.get("veg_type", "")
        ).lower()

        if effective_diet == "veg" and veg_type != "veg":
            continue

        if effective_diet == "jain":
            if veg_type != "veg":
                continue

            if not dish.get("jain_friendly", False):
                continue

        if effective_diet == "eggetarian":
            if veg_type not in {
                "veg", "egg", "eggetarian"
            }:
                continue

        if effective_budget is not None:
            try:
                if float(dish.get("price", 0)) > effective_budget:
                    continue
            except (TypeError, ValueError):
                continue

        if min_spice is not None:
            try:
                if int(dish.get("spice_level", 0)) < min_spice:
                    continue
            except (TypeError, ValueError):
                continue

        filtered.append(dish)

    result["dishes"] = filtered
    result["count"] = len(filtered)
    result["filtered_count"] = len(filtered)

    if not filtered:
        result["recommendation_message"] = (
            "No dishes matched your current dietary preferences, "
            "allergen restrictions, budget and spice preference. "
            "Try changing one of these preferences."
        )

    return _safe_menu(result)


# ---------------------------------------------------------------------------
# Twiggy Agent
# ---------------------------------------------------------------------------

class TwiggyAgent:
    """MCP-connected food ordering assistant."""

    def __init__(self, mcp_url: str = MCP_URL):
        self.mcp_url = mcp_url

    async def call_tool(
        self,
        session: ClientSession,
        tool_name: str,
        arguments: dict,
    ) -> Any:

        result = await session.call_tool(
            tool_name,
            arguments=arguments,
        )

        return _extract_result(result)

    async def handle_message(
        self,
        message: str,
        authorization: str,
        profile: dict | None = None,
    ) -> dict:

        if (
            not authorization
            or not authorization.startswith("Bearer ")
        ):
            return {
                "reply": "Please provide a valid Bearer token."
            }

        if not message or not message.strip():
            return {
                "reply": "What would you like to order?"
            }

        text = message.strip()
        lower = text.lower()

        try:
            async with streamable_http_client(
                self.mcp_url
            ) as (read_stream, write_stream):

                async with ClientSession(
                    read_stream, write_stream
                ) as session:

                    await session.initialize()

                    return await self._process(
                        session,
                        text,
                        lower,
                        authorization,
                        profile or {},
                    )

        except Exception as exc:
            print(
                f"[agent] MCP connection/processing failed: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )

            return {
                "reply": (
                    "I couldn't connect to the ordering service. "
                    "Please try again."
                )
            }

    async def _process(
        self,
        session: ClientSession,
        message: str,
        lower: str,
        authorization: str,
        profile: dict | None = None,
    ) -> dict:

        profile = profile or {}

        state = _conversation_state.setdefault(
            authorization,
            {
                "restaurant_id": None,
                "last_dish": None,
                "last_quantity": 0,
                "dish_choices": [],
                "pending_clarification": None,
                "preferred_cuisine": None,
                "preferred_budget": None,
                "preferred_veg_type": None,
                "preferred_eta": None,
                "preferred_city": None,
                "preferred_spice": None,
                "restaurant_choices": [],
            },
        )

        profile_city = profile.get("city")

        profile_diet = _normalise_diet(
            profile.get("diet")
        )

        profile_budget = profile.get("budget", 0) or 0

        if profile_city and not state.get("preferred_city"):
            state["preferred_city"] = profile_city

        pending = _pending_orders.get(authorization)

        # -------------------------------------------------------------------
        # 1. Pending order confirmation
        # -------------------------------------------------------------------

        if pending:

            if _is_no(message):
                _pending_orders.pop(authorization, None)

                return {
                    "reply": (
                        "Checkout cancelled. Nothing was placed."
                    )
                }

            if not _is_yes(message):
                return {
                    "reply": (
                        "You have an order awaiting confirmation. "
                        "Please reply yes to approve or no to cancel."
                    )
                }

            if pending.get("awaiting_high_value"):
                result = await self.call_tool(
                    session,
                    "place_order",
                    {
                        "authorization": authorization,
                        "confirmation_id": pending["confirmation_id"],
                        "confirm_high_value": True,
                    },
                )

                if "error" not in result:
                    _pending_orders.pop(authorization, None)

                return {
                    "reply": "Order placement result.",
                    "result": result,
                }

            if pending.get("requires_high_value"):
                pending["awaiting_high_value"] = True

                return {
                    "reply": (
                        "This order exceeds ₹2,000. "
                        "Do you explicitly approve the additional "
                        "high-value confirmation?"
                    )
                }

            result = await self.call_tool(
                session,
                "place_order",
                {
                    "authorization": authorization,
                    "confirmation_id": pending["confirmation_id"],
                },
            )

            if "error" not in result:
                _pending_orders.pop(authorization, None)

            return {
                "reply": "Order placement result.",
                "result": result,
            }

        # -------------------------------------------------------------------
        # 2. Vague food requests
        # -------------------------------------------------------------------

        if any(phrase in lower for phrase in [
            "something nice",
            "anything good",
            "surprise me",
            "recommend something",
            "suggest something",
            "something tasty",
        ]):

            state["pending_clarification"] = "food_preference"

            return {
                "reply": (
                    "I'd be happy to help! What kind of food "
                    "do you prefer? For example, Indian, Chinese, "
                    "vegetarian or non-vegetarian. You can also "
                    "mention your budget."
                )
            }

        # -------------------------------------------------------------------
        # 3. Restaurant search and food preferences
        # -------------------------------------------------------------------

        cuisine = _extract_cuisine(message)
        budget = _extract_budget(message)
        eta = _extract_eta(message)
        city = _extract_city(message)
        spice = _extract_spice(message)
        requested_diet = _extract_diet(message)

        explicit_search = (
            "menu" not in lower
            and any(word in lower for word in [
                "restaurant",
                "restaurants",
                "food places",
                "find food",
                "search food",
                "find me food",
            ])
        )

        has_food_preference = (
            state.get("pending_clarification")
            == "food_preference"
            or (
                requested_diet is not None
                and (
                    cuisine is not None
                    or budget is not None
                    or eta is not None
                )
            )
            or (
                spice is not None
                and (
                    budget is not None
                    or eta is not None
                )
            )
        )

        if explicit_search or has_food_preference:

            if cuisine:
                state["preferred_cuisine"] = cuisine

            if budget is not None:
                state["preferred_budget"] = budget

            if eta is not None:
                state["preferred_eta"] = eta

            if city:
                state["preferred_city"] = city

            if spice is not None:
                state["preferred_spice"] = spice

            if requested_diet:
                state["preferred_veg_type"] = requested_diet

            effective_diet = (
                state.get("preferred_veg_type")
                or profile_diet
            )

            effective_budget = state.get(
                "preferred_budget"
            )

            if (
                effective_budget is None
                and profile_budget > 0
            ):
                effective_budget = profile_budget

            search_city = (
                state.get("preferred_city")
                or profile_city
            )

            # Strict pure vegetarian restaurant search.
            veg_only = effective_diet in {"veg", "jain"}

            result = await self.call_tool(
                session,
                "search_restaurants",
                {
                    "city": search_city,
                    "cuisine": state.get("preferred_cuisine"),
                    "veg_only": veg_only,
                    "max_eta": state.get("preferred_eta"),
                    "max_dish_price": effective_budget,
                },
            )

            if "error" in result:
                return {
                    "reply": (
                        "Unable to search restaurants right now."
                    ),
                    "result": result,
                }

            restaurants = result.get("restaurants", [])

            if not isinstance(restaurants, list):
                restaurants = []

            restaurants = [
                _safe_restaurant(restaurant)
                for restaurant in restaurants
                if isinstance(restaurant, dict)
            ]

            requested_eta = state.get("preferred_eta")

            if requested_eta is not None:
                restaurants = [
                    restaurant
                    for restaurant in restaurants
                    if restaurant.get("eta_minutes") is not None
                    and restaurant.get("eta_minutes") <= requested_eta
                ]

            restaurants = restaurants[:10]

            state["restaurant_choices"] = restaurants
            state["dish_choices"] = []

            state["pending_clarification"] = (
                "restaurant_selection"
                if restaurants
                else None
            )

            if not restaurants:
                return {
                    "reply": (
                        "I couldn't find matching restaurants. "
                        "Would you like to try another cuisine, "
                        "increase your budget or increase your "
                        "delivery time?"
                    ),
                    "result": {
                        "restaurants": [],
                        "count": 0,
                    },
                }

            return {
                "reply": (
                    "Here are the restaurants matching your "
                    "preferences. Please select one by number "
                    "or restaurant ID."
                ),
                "result": {
                    "restaurants": [
                        {
                            "option": index + 1,
                            **restaurant,
                        }
                        for index, restaurant in enumerate(
                            restaurants
                        )
                    ],
                    "count": len(restaurants),
                },
            }

        # -------------------------------------------------------------------
        # 4. Restaurant selection
        # -------------------------------------------------------------------

        if state.get("restaurant_choices"):

            restaurant_match = re.search(
                r"\bR\d+\b",
                message,
                re.IGNORECASE,
            )

            number_match = re.fullmatch(
                r"\s*(?:option\s*)?([1-9]\d*)\s*",
                lower,
            )

            selected_restaurant = None
            choices = state["restaurant_choices"]

            if restaurant_match:
                restaurant_id = (
                    restaurant_match.group().upper()
                )

                selected_restaurant = next(
                    (
                        restaurant
                        for restaurant in choices
                        if str(
                            restaurant.get("id", "")
                        ).upper() == restaurant_id
                    ),
                    None,
                )

            elif number_match:
                number = int(number_match.group(1))

                if 1 <= number <= len(choices):
                    selected_restaurant = choices[
                        number - 1
                    ]

            if selected_restaurant:

                restaurant_id = selected_restaurant["id"]

                state["restaurant_id"] = restaurant_id
                state["restaurant_choices"] = []
                state["dish_choices"] = []
                state["pending_clarification"] = None

                effective_diet = (
                    state.get("preferred_veg_type")
                    or profile_diet
                )

                effective_budget = state.get(
                    "preferred_budget"
                )

                if (
                    effective_budget is None
                    and profile_budget > 0
                ):
                    effective_budget = profile_budget

                result = await self.call_tool(
                    session,
                    "get_menu",
                    {
                        "restaurant_id": restaurant_id,
                        "veg_type": (
                            "veg"
                            if effective_diet in {"veg", "jain"}
                            else None
                        ),
                        "jain_only": effective_diet == "jain",
                        "max_price": effective_budget,
                        "max_spice": None,
                    },
                )

                if "error" in result:
                    return {
                        "reply": "Unable to retrieve the menu.",
                        "result": result,
                    }

                result = _filter_menu_result(
                    result,
                    profile,
                    diet=effective_diet,
                    budget=effective_budget,
                    min_spice=state.get("preferred_spice"),
                )

                dishes = result.get("dishes", [])

                state["dish_choices"] = dishes
                state["last_quantity"] = 1

                return {
                    "reply": (
                        f"Here is the menu for "
                        f"{selected_restaurant.get('name', restaurant_id)}. "
                        "You can select a dish by number."
                    ),
                    "result": result,
                }

            if number_match or restaurant_match:
                return {
                    "reply": (
                        "That selection is not in the list. "
                        "Please choose one of the displayed options."
                    )
                }

        # -------------------------------------------------------------------
        # 5. Numbered dish selection
        # -------------------------------------------------------------------

        if state.get("dish_choices"):

            choice_match = re.fullmatch(
                r"\s*(?:option\s*)?([1-9]\d*)\s*",
                lower,
            )

            if choice_match:
                choice_number = int(choice_match.group(1))
                choices = state["dish_choices"]

                if 1 <= choice_number <= len(choices):
                    dish = choices[choice_number - 1]

                    quantity = (
                        state.get("last_quantity", 1) or 1
                    )

                    result = await self.call_tool(
                        session,
                        "add_to_cart",
                        {
                            "dish_id": dish["id"],
                            "quantity": quantity,
                            "authorization": authorization,
                        },
                    )

                    if "error" not in result:
                        state["last_dish"] = dish
                        state["last_quantity"] = quantity
                        state["dish_choices"] = []

                    return {
                        "reply": (
                            f"Cart update for {quantity}x "
                            f"{dish['name']}."
                        ),
                        "result": result,
                    }

                return {
                    "reply": (
                        f"Please select a number between 1 "
                        f"and {len(choices)}."
                    )
                }

        # -------------------------------------------------------------------
        # 6. Quantity changes
        # -------------------------------------------------------------------

        if state.get("last_dish") and any(
            phrase in lower for phrase in [
                "make it two",
                "make it 2",
                "make that two",
                "make that 2",
                "change it to two",
                "change it to 2",
                "add another one",
                "add one more",
                "another one",
            ]
        ):

            dish = state["last_dish"]

            previous_quantity = state.get(
                "last_quantity", 1
            )

            requested_match = re.search(
                r"\b(?:two|2)\b", lower
            )

            if requested_match:
                new_quantity = 2
                additional_quantity = max(
                    0, new_quantity - previous_quantity
                )
            else:
                additional_quantity = 1
                new_quantity = previous_quantity + 1

            if additional_quantity == 0:
                return {
                    "reply": (
                        f"You already have {new_quantity}x "
                        f"{dish['name']} added."
                    )
                }

            if new_quantity > 20:
                return {
                    "reply": (
                        "Quantity must be between 1 and 20."
                    )
                }

            result = await self.call_tool(
                session,
                "add_to_cart",
                {
                    "dish_id": dish["id"],
                    "quantity": additional_quantity,
                    "authorization": authorization,
                },
            )

            if "error" not in result:
                state["last_quantity"] = new_quantity

            return {
                "reply": (
                    f"Updated your quantity of {dish['name']} "
                    f"to {new_quantity}."
                ),
                "result": result,
            }

        # -------------------------------------------------------------------
        # 7. Get menu
        # -------------------------------------------------------------------

        if "menu" in lower:

            restaurant_match = re.search(
                r"\bR\d+\b",
                message,
                re.IGNORECASE,
            )

            restaurant_id = (
                restaurant_match.group().upper()
                if restaurant_match
                else state.get("restaurant_id")
            )

            if not restaurant_id:
                state["pending_clarification"] = "restaurant"

                return {
                    "reply": (
                        "Which restaurant would you like to explore? "
                        "Please provide its ID, for example R040."
                    )
                }

            state["restaurant_id"] = restaurant_id
            state["restaurant_choices"] = []

            effective_diet = (
                requested_diet
                or state.get("preferred_veg_type")
                or profile_diet
            )

            effective_budget = budget

            if effective_budget is None:
                effective_budget = state.get(
                    "preferred_budget"
                )

            if (
                effective_budget is None
                and profile_budget > 0
            ):
                effective_budget = profile_budget

            effective_spice = (
                spice
                if spice is not None
                else state.get("preferred_spice")
            )

            result = await self.call_tool(
                session,
                "get_menu",
                {
                    "restaurant_id": restaurant_id,
                    "veg_type": (
                        "veg"
                        if effective_diet in {"veg", "jain"}
                        else None
                    ),
                    "jain_only": effective_diet == "jain",
                    "max_price": effective_budget,
                    "max_spice": None,
                },
            )

            if "error" in result:
                return {
                    "reply": "Unable to retrieve the menu.",
                    "result": result,
                }

            result = _filter_menu_result(
                result,
                profile,
                diet=effective_diet,
                budget=effective_budget,
                min_spice=effective_spice,
            )

            state["dish_choices"] = result.get(
                "dishes", []
            )

            state["last_quantity"] = 1
            state["pending_clarification"] = None

            return {
                "reply": (
                    "Here is the menu. You can select a dish "
                    "by number or dish ID."
                ),
                "result": result,
            }

        # -------------------------------------------------------------------
        # 8. Add dish using dish ID
        # -------------------------------------------------------------------

        if (
            any(word in lower for word in ["add", "cart"])
            and re.search(
                r"\bD\d+\b", message, re.IGNORECASE
            )
        ):

            dish_match = re.search(
                r"\bD\d+\b",
                message,
                re.IGNORECASE,
            )

            message_without_dish = re.sub(
                r"\bD\d+\b",
                "",
                lower,
                flags=re.IGNORECASE,
            )

            quantity_match = re.search(
                r"\b(\d+)\s*(?:x|pieces?|plates?)?\b",
                message_without_dish,
            )

            quantity = (
                int(quantity_match.group(1))
                if quantity_match
                else 1
            )

            if not 1 <= quantity <= 20:
                return {
                    "reply": (
                        "Quantity must be between 1 and 20."
                    )
                }

            dish_id = dish_match.group().upper()

            result = await self.call_tool(
                session,
                "add_to_cart",
                {
                    "dish_id": dish_id,
                    "quantity": quantity,
                    "authorization": authorization,
                },
            )

            if "error" not in result:
                state["last_quantity"] = quantity

                state["last_dish"] = {
                    "id": dish_id,
                    "name": dish_id,
                }

                state["dish_choices"] = []

            return {
                "reply": "Cart update result.",
                "result": result,
            }

        # -------------------------------------------------------------------
        # 9. Add dish by name
        # -------------------------------------------------------------------

        if (
            any(word in lower for word in [
                "add", "order", "get", "want"
            ])
            and not re.search(
                r"\bD\d+\b", message, re.IGNORECASE
            )
            and not any(word in lower for word in [
                "preview",
                "track",
                "cancel",
                "restaurant",
                "menu",
                "cart",
                "checkout",
                "summary",
                "review",
            ])
        ):

            restaurant_match = re.search(
                r"\bR\d+\b",
                message,
                re.IGNORECASE,
            )

            restaurant_id = (
                restaurant_match.group().upper()
                if restaurant_match
                else state.get("restaurant_id")
            )

            if not restaurant_id:
                state["pending_clarification"] = "restaurant"

                return {
                    "reply": (
                        "Which restaurant would you like to order from? "
                        "Please provide its ID, for example R040."
                    )
                }

            state["restaurant_id"] = restaurant_id

            quantity_match = re.search(
                r"\b(\d+)\s*(?:x|plates?|pieces?)?\b",
                lower,
            )

            quantity = (
                int(quantity_match.group(1))
                if quantity_match
                else 1
            )

            if not 1 <= quantity <= 20:
                return {
                    "reply": (
                        "Quantity must be between 1 and 20."
                    )
                }

            dish_query = re.sub(
                r"\bR\d+\b",
                "",
                lower,
                flags=re.IGNORECASE,
            )

            dish_query = re.sub(
                r"\b\d+\b", "", dish_query
            )

            dish_query = re.sub(
                r"\b(?:add|order|from|for|please|want|i|get|"
                r"me|x|plates?|pieces?)\b",
                " ",
                dish_query,
            )

            dish_query = " ".join(
                dish_query.split()
            )

            if not dish_query:
                return {
                    "reply": "Which dish would you like?"
                }

            menu = await self.call_tool(
                session,
                "get_menu",
                {"restaurant_id": restaurant_id},
            )

            if "error" in menu:
                return {
                    "reply": "Unable to retrieve the menu.",
                    "result": menu,
                }

            effective_diet = (
                state.get("preferred_veg_type")
                or profile_diet
            )

            effective_budget = state.get(
                "preferred_budget"
            )

            if (
                effective_budget is None
                and profile_budget > 0
            ):
                effective_budget = profile_budget

            menu = _filter_menu_result(
                menu,
                profile,
                diet=effective_diet,
                budget=effective_budget,
                min_spice=state.get("preferred_spice"),
            )

            dishes = menu.get("dishes", [])

            matches = [
                dish
                for dish in dishes
                if dish_query in str(
                    dish.get("name", "")
                ).lower()
            ]

            if not matches:
                return {
                    "reply": (
                        f"I couldn't find '{dish_query}' among "
                        "the dishes matching your current "
                        "preferences. Please check the dish "
                        "name or preferences."
                    )
                }

            if len(matches) > 1:
                state["dish_choices"] = matches
                state["last_quantity"] = quantity

                return {
                    "reply": (
                        "I found multiple matching dishes. "
                        "Please select an option by number."
                    ),
                    "result": [
                        {
                            "option": index + 1,
                            "id": dish["id"],
                            "name": dish["name"],
                            "price": dish["price"],
                        }
                        for index, dish in enumerate(matches)
                    ],
                }

            dish = matches[0]

            result = await self.call_tool(
                session,
                "add_to_cart",
                {
                    "dish_id": dish["id"],
                    "quantity": quantity,
                    "authorization": authorization,
                },
            )

            if "error" not in result:
                state["last_dish"] = dish
                state["last_quantity"] = quantity
                state["dish_choices"] = []

            return {
                "reply": (
                    f"Cart update for {quantity}x "
                    f"{dish['name']}."
                ),
                "result": result,
            }

        # -------------------------------------------------------------------
        # 10. View cart
        # -------------------------------------------------------------------

        if any(phrase in lower for phrase in [
            "view cart",
            "show cart",
            "my cart",
            "check cart",
            "cart items",
        ]):

            result = await self.call_tool(
                session,
                "view_cart",
                {"authorization": authorization},
            )

            return {
                "reply": "Here is your cart.",
                "result": result,
            }

        # -------------------------------------------------------------------
        # 11. Preview order
        # -------------------------------------------------------------------

        if any(phrase in lower for phrase in [
            "preview my order",
            "preview order",
            "preview",
            "checkout",
            "place order",
            "order summary",
            "review order",
        ]):

            result = await self.call_tool(
                session,
                "preview_order",
                {"authorization": authorization},
            )

            if "error" in result:
                return {
                    "reply": "Unable to preview your order.",
                    "result": result,
                }

            confirmation_id = result.get(
                "confirmation_id"
            )

            if not confirmation_id:
                return {
                    "reply": (
                        "Order preview did not return "
                        "a confirmation ID."
                    ),
                    "result": result,
                }

            requires_high_value = result.get(
                "requires_extra_confirmation",
                False,
            )

            _pending_orders[authorization] = {
                "confirmation_id": confirmation_id,
                "requires_high_value": requires_high_value,
                "awaiting_high_value": False,
            }

            return {
                "reply": (
                    "Please review your order. "
                    "Reply yes to approve or no to cancel."
                ),
                "result": result,
            }

        # -------------------------------------------------------------------
        # 12. Track order
        # -------------------------------------------------------------------

        if "track" in lower:

            order_match = re.search(
                r"\b\d+\b", message
            )

            if not order_match:
                return {
                    "reply": "Please provide your order ID."
                }

            result = await self.call_tool(
                session,
                "track_order",
                {
                    "order_id": int(order_match.group()),
                    "authorization": authorization,
                },
            )

            return {
                "reply": "Here is your order status.",
                "result": result,
            }

        # -------------------------------------------------------------------
        # 13. Cancel order
        # -------------------------------------------------------------------

        if "cancel" in lower:

            order_match = re.search(
                r"\b\d+\b", message
            )

            if not order_match:
                return {
                    "reply": (
                        "Please provide your order ID to cancel."
                    )
                }

            result = await self.call_tool(
                session,
                "cancel_order",
                {
                    "order_id": int(order_match.group()),
                    "authorization": authorization,
                },
            )

            return {
                "reply": "Cancellation result.",
                "result": result,
            }

        # -------------------------------------------------------------------
        # 14. General response
        # -------------------------------------------------------------------

        return {
            "reply": (
                "I can help you search restaurants, view menus, "
                "add dishes, check your cart, preview orders, "
                "track orders and cancel orders. "
                "Please provide a specific request."
            )
        }


# ---------------------------------------------------------------------------
# Global agent instance
# ---------------------------------------------------------------------------

agent = TwiggyAgent()