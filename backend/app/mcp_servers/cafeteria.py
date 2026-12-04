from __future__ import annotations

from fastapi import HTTPException

from app.data import CAFETERIA_TIMINGS, MENU, MOCK_CAFETERIA_TIMINGS, MOCK_DATA_NOTICE, MOCK_MENU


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
            raise HTTPException(status_code=404, detail=f"No menu found for meal '{meal}'.")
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
