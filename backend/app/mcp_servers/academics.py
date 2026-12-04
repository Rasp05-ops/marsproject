from __future__ import annotations

from app.data import EXAMS, MOCK_COURSES, MOCK_DATA_NOTICE, MOCK_STUDENT_PROFILE


class AcademicsServer:
    source = "https://iitr.ac.in/Academics/Academic%20Calendar.html"

    def summary(self) -> dict:
        average_attendance = round(sum(course["attendance"] for course in MOCK_COURSES) / len(MOCK_COURSES))
        return {
            "profile": MOCK_STUDENT_PROFILE,
            "cgpa": MOCK_STUDENT_PROFILE["cgpa"],
            "average_attendance": average_attendance,
            "courses": MOCK_COURSES,
            "student_data_source": "mock",
            "student_data_message": MOCK_DATA_NOTICE,
            "exams": EXAMS,
            "public_calendar": {
                "semester": "Autumn 2026-27",
                "retrieval_mode": "static_snapshot",
                "calendar_url": "https://iitr.ac.in/Academics/static/Calendar/Autumn%202026-27/Autumn_Calander_2026-27_All_Programme_other_than_MBA.pdf",
                "classes_begin": "2026-07-16",
                "first_year_classes_begin": "2026-07-27",
                "mid_term_exams": ["2026-09-10", "2026-09-15"],
                "last_teaching_day": "2026-11-11",
                "end_term_exams": ["2026-11-13", "2026-11-24"],
                "foundation_day": "2026-11-25",
                "spring_registration": ["2027-01-07", "2027-01-08"],
                "spring_classes_begin": "2027-01-11",
                "re_exam": ["2027-01-11", "2027-01-13"],
                "holidays": [
                    {"name": "Diwali", "date": "2026-11-08"},
                    {"name": "Guru Nanak's Birthday", "date": "2026-11-24"},
                    {"name": "Christmas", "date": "2026-12-25"},
                ],
            },
            "source_status": "public",
        }

    def low_attendance(self, threshold: int = 75) -> list[dict]:
        return [course for course in MOCK_COURSES if course["attendance"] < threshold]


academics_server = AcademicsServer()
