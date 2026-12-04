from __future__ import annotations

from datetime import date


MOCK_DATA_NOTICE = "MOCK DATA: for demonstration only; this is not official IIT Roorkee information."

MOCK_BOOKS = [
    {
        "id": "mock-book-001",
        "title": "Sample Algorithms Textbook (mock)",
        "author": "Demo Author",
        "status": "available",
        "due": None,
        "url": None,
        "availability": "MOCK DATA — not actual MGCL stock.",
        "data_source": "mock",
    },
    {
        "id": "mock-book-002",
        "title": "Sample Systems Design Book (mock)",
        "author": "Demo Author",
        "status": "borrowed",
        "due": None,
        "url": None,
        "availability": "MOCK DATA — not actual MGCL stock.",
        "data_source": "mock",
    },
    {
        "id": "mock-book-003",
        "title": "Sample Data Science Handbook (mock)",
        "author": "Demo Author",
        "status": "reserved",
        "due": None,
        "url": None,
        "availability": "MOCK DATA — not actual MGCL stock.",
        "data_source": "mock",
    },
]

MENU = {}

CAFETERIA_TIMINGS = {}

MOCK_MENU = {
    "breakfast": ["Poha (mock)", "Idli sambar (mock)", "Fruit (mock)"],
    "lunch": ["Rice and dal (mock)", "Roti and seasonal vegetables (mock)", "Curd (mock)"],
    "snacks": ["Tea (mock)", "Samosa (mock)"],
    "dinner": ["Rice and paneer curry (mock)", "Roti and vegetables (mock)"],
}

MOCK_CAFETERIA_TIMINGS = {
    "breakfast": "7:30 AM - 9:30 AM (mock)",
    "lunch": "12:30 PM - 2:30 PM (mock)",
    "snacks": "4:30 PM - 6:00 PM (mock)",
    "dinner": "7:30 PM - 9:30 PM (mock)",
}

EVENTS = [
    {
        "id": "iitr-sangram-2026",
        "name": "Sangram",
        "org": "IIT Roorkee",
        "date": "2026-10-03",
        "time": "3-4 October 2026",
        "venue": "IIT Roorkee",
        "tag": "Institute",
        "url": "https://iitr.ac.in/Academics/static/Calendar/Autumn%202026-27/Autumn_Calander_2026-27_All_Programme_other_than_MBA.pdf",
        "data_source": "official_static",
    },
    {
        "id": "iitr-thomso-2026",
        "name": "Thomso",
        "org": "IIT Roorkee",
        "date": "2026-10-09",
        "time": "9-11 October 2026",
        "venue": "IIT Roorkee",
        "tag": "Institute",
        "url": "https://iitr.ac.in/Academics/static/Calendar/Autumn%202026-27/Autumn_Calander_2026-27_All_Programme_other_than_MBA.pdf",
        "data_source": "official_static",
    },
    {
        "id": "iitr-foundation-day-2026",
        "name": "Institute Foundation Day",
        "org": "IIT Roorkee",
        "date": "2026-11-25",
        "time": "All day",
        "venue": "IIT Roorkee",
        "tag": "Institute",
        "url": "https://iitr.ac.in/Academics/static/Calendar/Autumn%202026-27/Autumn_Calander_2026-27_All_Programme_other_than_MBA.pdf",
        "data_source": "official_static",
    },
]

MOCK_NOTICES = [
    {
        "id": "mock-notice-001",
        "title": "DEMO: Sample campus announcement",
        "from": "CampusIQ mock data",
        "date": date.today().isoformat(),
        "urgent": False,
        "url": None,
        "data_source": "mock",
    },
    {
        "id": "mock-notice-002",
        "title": "DEMO: Sample student services reminder",
        "from": "CampusIQ mock data",
        "date": date.today().isoformat(),
        "urgent": False,
        "url": None,
        "data_source": "mock",
    },
]

MOCK_COURSES = [
    {"code": "DEMO-101", "name": "Sample Algorithms", "prof": "Demo Faculty", "attendance": 82, "grade": "A", "data_source": "mock"},
    {"code": "DEMO-205", "name": "Sample Systems", "prof": "Demo Faculty", "attendance": 74, "grade": "B+", "data_source": "mock"},
    {"code": "DEMO-310", "name": "Sample Data Science", "prof": "Demo Faculty", "attendance": 91, "grade": "A-", "data_source": "mock"},
]

MOCK_STUDENT_PROFILE = {
    "name": "Demo Student",
    "institute": "IIT Roorkee",
    "program": "Sample programme",
    "semester": "Autumn 2026-27",
    "today": date.today().isoformat(),
    "cgpa": 8.2,
    "data_source": "mock",
}

EXAMS = [
    {"course_code": "MIDTERM", "course": "Mid-term examinations", "date": "2026-09-10", "time": "through 2026-09-15"},
    {"course_code": "ENDTERM", "course": "End-term examinations", "date": "2026-11-13", "time": "through 2026-11-24"},
    {"course_code": "REEXAM", "course": "Re-examination / second examination", "date": "2027-01-11", "time": "through 2027-01-13"},
]

PROFILE = {
    "name": "IIT Roorkee",
    "institute": "IIT Roorkee",
    "program": "Public institute calendar",
    "semester": "Autumn 2026-27",
    "today": date.today().isoformat(),
    "cgpa": None,
}
