from __future__ import annotations

from fastmcp import FastMCP

from app.data import EXAMS, MOCK_COURSES, MOCK_DATA_NOTICE, MOCK_STUDENT_PROFILE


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
        """Sample student record: CGPA, per-course attendance and grades. All MOCK DATA."""
        average_attendance = round(sum(course["attendance"] for course in MOCK_COURSES) / len(MOCK_COURSES))
        return {
            "data_source": "mock",
            "profile": MOCK_STUDENT_PROFILE,
            "cgpa": MOCK_STUDENT_PROFILE["cgpa"],
            "average_attendance": average_attendance,
            "courses": MOCK_COURSES,
            "student_data_source": "mock",
            "student_data_message": MOCK_DATA_NOTICE,
        }

    def summary(self) -> dict:
        """Everything the Academics page shows (REST only): the mock record plus the official calendar.

        The assistant gets the two halves as separate MCP tools, so official dates are never
        returned in the same result as mock data (the answer evaluation's mock-label check
        caught that mix)."""
        calendar = self.calendar()
        return {
            **self.student_record(),
            "data_source": "mixed",
            "exams": calendar["exams"],
            "public_calendar": {key: value for key, value in calendar.items() if key not in {"exams", "data_source"}},
            "source_status": "public",
        }

    def low_attendance(self, threshold: int = 75) -> list[dict]:
        return [course for course in MOCK_COURSES if course["attendance"] < threshold]


academics_server = AcademicsServer()


# --- MCP server -------------------------------------------------------------

academics_mcp = FastMCP(
    "academics",
    instructions="Official academic calendar dates (exams, semester dates, holidays) and a sample student record (CGPA, attendance, grades) that is MOCK DATA.",
)


@academics_mcp.tool
def summary() -> dict:
    """Get the student's academic record: CGPA, per-course attendance percentages and grades.

    Use for CGPA, GPA, grades, marks, or an attendance overview. All values are MOCK DATA
    (sample records, not a real student) and must be labeled as such.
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
def low_attendance(threshold: int = 75) -> list[dict]:
    """List courses whose attendance percentage is below `threshold` (default 75).

    Use when the user asks which courses they are short on attendance in, or which
    are below a given percentage.
    """
    return academics_server.low_attendance(threshold=threshold)
