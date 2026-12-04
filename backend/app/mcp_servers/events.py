from __future__ import annotations

from datetime import date, timedelta

from app.data import EVENTS


class EventsServer:
    source = "public_calendar_snapshot_with_mock_samples"

    def _mock_events(self) -> list[dict]:
        today = date.today()
        samples = [
            ("mock-event-001", "DEMO: Coding meetup", 1, "6:00 PM"),
            ("mock-event-002", "DEMO: Cultural evening", 3, "7:00 PM"),
            ("mock-event-003", "DEMO: Robotics workshop", 5, "4:00 PM"),
        ]
        return [
            {
                "id": event_id,
                "name": name,
                "org": "CampusIQ mock data",
                "date": (today + timedelta(days=offset)).isoformat(),
                "time": time,
                "venue": "Demo venue",
                "tag": "Mock",
                "url": None,
                "data_source": "mock",
            }
            for event_id, name, offset, time in samples
        ]

    def list_events(self, tag: str | None = None, limit: int | None = None) -> list[dict]:
        events = [*EVENTS, *self._mock_events()]
        if tag:
            events = [event for event in events if event["tag"].lower() == tag.lower()]
        events = sorted(events, key=lambda event: event["date"])
        return events[:limit] if limit else events

    def count_this_week(self) -> int:
        today = date.today()
        week_end = today + timedelta(days=7)
        return sum(
            today <= date.fromisoformat(event["date"]) <= week_end
            for event in self.list_events()
        )

    def list_upcoming_events(self, limit: int | None = None) -> list[dict]:
        today = date.today()
        upcoming = [event for event in self.list_events() if date.fromisoformat(event["date"]) >= today]
        return upcoming[:limit] if limit else upcoming


events_server = EventsServer()
