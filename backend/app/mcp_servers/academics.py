from __future__ import annotations

from fastmcp import FastMCP

from app.data import EXAMS, PERSONAL_RECORD_STATUS


class AcademicsServer:
    source = "https://iitr.ac.in/Academics/Academic%20Calendar.html"

    def calendar(self) -> dict:
        """Official dates from the published Autumn 2026-27 calendar (a static snapshot)."""
        return {
            "semester": "Autumn 2026-27",
            "data_source": "official_static",
            "retrieval_mode": "static_snapshot",
            "calendar_url": "https://iitr.ac.in/Academics/static/Calendar/Autumn%202026-27/Autumn_Calander_2026-27_All_Programme_other_than_MBA.pdf",
            "classes_begin": "2026-07-16",
            "first_year_classes_begin": "2026-07-27",
            "mid_term_exams": ["2026-09-10", "2026-09-15"],
            "last_teaching_day": "2026-11-11",
            "end_term_exams": ["2026-11-13", "2026-11-24"],
            "foundation_day": "2026-11-25",
            "grades_communicated_by": "2026-12-03",
            "ug_winter_vacation": ["2026-12-05", "2027-01-06"],
            "spring_registration": ["2027-01-07", "2027-01-08"],
            "spring_classes_begin": "2027-01-11",
            "re_exam": ["2027-01-11", "2027-01-13"],
            "holidays": [
                {"name": "Diwali", "date": "2026-11-08"},
                {"name": "Guru Nanak's Birthday", "date": "2026-11-24"},
                {"name": "Christmas", "date": "2026-12-25"},
            ],
            "exams": EXAMS,
        }

    def student_record(self) -> dict:
        """Personal records are per student and are not part of CampusIQ: returns a status, never data."""
        return dict(PERSONAL_RECORD_STATUS)

    def summary(self) -> dict:
        """Everything the Academics page shows (REST only): official calendar dates and exam windows.

        No student-specific values are included: the dashboard is shared by every student."""
        calendar = self.calendar()
        return {
            "data_source": "official_static",
            "exams": calendar["exams"],
            "public_calendar": {key: value for key, value in calendar.items() if key not in {"exams", "data_source"}},
            "personal_record": self.student_record(),
            "source_status": "public",
        }

    def low_attendance(self, threshold: int = 75) -> dict:
        """Attendance is personal; like the record itself it is not available here."""
        return {**self.student_record(), "threshold": threshold}


academics_server = AcademicsServer()


# --- MCP server -------------------------------------------------------------

academics_mcp = FastMCP(
    "academics",
    instructions="Official academic calendar dates (exams, semester dates, holidays). Personal records (CGPA, attendance, grades) are not connected and are never returned.",
)


@academics_mcp.tool
def summary() -> dict:
    """Check whether the asking student's personal academic record is available.

    Use for CGPA, GPA, grades, marks, or an attendance overview. CampusIQ is shared by many
    students and holds no individual records, so this returns status 'not_connected' and a
    message telling the student where to find their own record. Never invent values.
    """
    return academics_server.student_record()


@academics_mcp.tool
def calendar() -> dict:
    """Get official dates from the published academic calendar (Autumn 2026-27).

    Use for when classes start, mid-term (mid-sem) and end-term (end-sem) exam dates,
    the last teaching day, when grades are released, winter vacation, spring registration,
    re-exams, and holidays.
    """
    return academics_server.calendar()


@academics_mcp.tool
def low_attendance(threshold: int = 75) -> dict:
    """Answer which of the student's courses are below `threshold` percent attendance (default 75).

    Use when the user asks which courses they are short on attendance in. Attendance is
    personal and not connected, so this returns status 'not_connected' with a message;
    for the attendance rules themselves, search the official documents instead.
    """
    return academics_server.low_attendance(threshold=threshold)
