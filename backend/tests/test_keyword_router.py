import pytest

from app.core.keyword_router import canned_answer, route_tools, route_with_history


def tools(message):
    return [name for name, _ in route_tools(message)]


@pytest.mark.parametrize(
    "message",
    ["what is the weather", "great food here? no, just saying great", "I want to bookmark this page", "feedback form", "notebook prices"],
)
def test_substrings_do_not_trigger_tools(message):
    # "weather" contains "eat", "bookmark" contains "book", "feedback" contains "fee"
    assert "library.search_books" not in tools(message) or "book" in message.split()
    assert "notices.list_notices" not in tools(message)


def test_weather_routes_nowhere():
    assert tools("What's the weather in Roorkee?") == []


def test_help_prefix_still_routes():
    assert canned_answer("help me find a book on fluid mechanics") == ""
    assert route_tools("help me find a book on fluid mechanics") == [("library.search_books", {"query": "fluid mechanics"})]


def test_exact_help_is_canned():
    assert canned_answer("Help!") != ""
    assert canned_answer("hi") != ""


def test_meal_is_extracted():
    assert route_tools("What's for dinner?") == [("cafeteria.get_menu", {"meal": "dinner"})]
    assert route_tools("any snacks?")[0] == ("cafeteria.get_menu", {"meal": "snacks"})


def test_low_attendance_threshold():
    assert route_tools("which courses have attendance below 80%?") == [("academics.low_attendance", {"threshold": 80})]


def test_policy_questions_go_to_documents_not_mock_record():
    assert tools("What is the attendance policy?") == ["handbook.search_documents"]
    assert tools("How do I convert my CGPA to a percentage?") == ["handbook.search_documents"]
    assert tools("What happens if someone is caught cheating in an exam?") == ["handbook.search_documents"]


def test_library_service_questions_go_to_documents():
    assert tools("What are the library opening hours during exams?") == ["handbook.search_documents"]
    assert tools("Find books on compilers") == ["library.search_books"]


def test_mess_menu_vs_mess_rules():
    assert tools("Show me the full mess menu") == ["cafeteria.get_menu"]
    assert "handbook.search_documents" in tools("What are the mess rules?")


def test_multi_domain():
    assert set(tools("What's for dinner and are there any events tonight?")) == {"cafeteria.get_menu", "events.list_upcoming_events"}


def test_follow_up_uses_previous_user_turn():
    history = [{"role": "user", "text": "Tell me about Thomso"}, {"role": "assistant", "text": "It is the cultural fest."}]
    routes, used = route_with_history("when is it?", history)
    assert used and [name for name, _ in routes] == ["events.list_upcoming_events"]


def test_follow_up_not_used_when_message_routes_itself():
    history = [{"role": "user", "text": "Tell me about Thomso"}]
    routes, used = route_with_history("and dinner?", history)
    assert not used and routes == [("cafeteria.get_menu", {"meal": "dinner"})]


def test_dates_go_to_official_calendar_and_record_questions_to_mock_record():
    assert tools("When do end-term exams start?") == ["academics.calendar"]
    assert tools("What is my CGPA?") == ["academics.summary"]
    assert set(tools("Show my attendance and the exam timetable")) == {"academics.summary", "academics.calendar"}
