from __future__ import annotations

from typing import Literal

from fastmcp import FastMCP

from app.data import CAFETERIA_TIMINGS, MENU, MOCK_CAFETERIA_TIMINGS, MOCK_DATA_NOTICE, MOCK_MENU


class UnknownMealError(LookupError):
    """Raised for a meal name with no menu. The web layer turns it into a 404;
    through MCP it reaches the model as a tool error it can recover from."""


class CafeteriaServer:
    source = "official_mess_menu_unavailable"
    source_url = "https://www.iitr.ac.in/azadbhawan/mess.html"

    def _dataset(self) -> tuple[dict, dict, str, str | None]:
        if MENU:
            return MENU, CAFETERIA_TIMINGS, "available", None
        message = f"{MOCK_DATA_NOTICE} Sample menu and meal times are not current mess information."
        return MOCK_MENU, MOCK_CAFETERIA_TIMINGS, "mock", message

    def get_menu(self, meal: str = "lunch") -> dict:
        meal_key = meal.lower()
        menus, timings, status, message = self._dataset()
        if meal_key not in menus:
            raise UnknownMealError(f"No menu found for meal '{meal}'.")
        return {
            "meal": meal_key,
            "items": menus[meal_key],
            "timing": timings.get(meal_key),
            "status": status,
            "message": message,
            "source_url": self.source_url,
            "data_source": "official" if status == "available" else "mock",
        }

    def all_menus(self) -> dict:
        menus, timings, status, message = self._dataset()
        return {
            "menus": menus,
            "timings": timings,
            "status": status,
            "message": message,
            "source_url": self.source_url,
            "data_source": "official" if status == "available" else "mock",
        }


cafeteria_server = CafeteriaServer()


# --- MCP server -------------------------------------------------------------

cafeteria_mcp = FastMCP(
    "cafeteria",
    instructions="Mess / cafeteria menus and meal timings. Data is labeled MOCK when no official menu is published.",
)


@cafeteria_mcp.tool
def get_menu(meal: Literal["breakfast", "lunch", "snacks", "dinner"] = "lunch") -> dict:
    """Get the menu and serving time for one meal.

    Use for questions about food, what to eat, or a specific meal. Pick the meal the
    user asked about; use "dinner" for tonight/evening food and "snacks" for evening tea.
    """
    return cafeteria_server.get_menu(meal)


@cafeteria_mcp.tool
def all_menus() -> dict:
    """Get the menus and timings for every meal of the day."""
    return cafeteria_server.all_menus()
