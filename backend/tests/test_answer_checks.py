from evals.answer_checks import (
    check_cites_document,
    check_expected_tools,
    check_mock_labeled,
    check_result_field,
    faithfulness_score,
)

MOCK = {"cafeteria.get_menu": {"meal": "lunch", "status": "mock", "items": ["Rice (mock)"]}}
DOCS = {"handbook.search_documents": [{"title": "Attendance policy for the students (Senate item 101.5)", "url": "https://x/101.5.pdf"}]}


def test_mock_label():
    assert check_mock_labeled("MOCK DATA: rice", MOCK) is True
    assert check_mock_labeled("Lunch is rice", MOCK) is False
    assert check_mock_labeled("anything", {"notices.list_notices": [{"data_source": "live"}]}) is None


def test_citation():
    assert check_cites_document("Per the Attendance policy for the students, ...", DOCS) is True
    assert check_cites_document("See https://x/101.5.pdf", DOCS) is True
    assert check_cites_document("Attendance is expected.", DOCS) is False
    assert check_cites_document("x", {}) is None


def test_expected_tools_and_follow_up():
    assert check_expected_tools(["cafeteria.get_menu", "events.list_events"], [["cafeteria.get_menu"]]) is True
    assert check_expected_tools([], [[]]) is True
    assert check_expected_tools(["library.search_books"], [[]]) is False
    assert check_result_field({"cafeteria.get_menu": {"meal": "breakfast"}}, {"tool": "cafeteria.get_menu", "field": "meal", "equals": "breakfast"})


def test_faithfulness_score():
    assert faithfulness_score({"claims": 4, "unsupported": ["x"]}) == 0.75
    assert faithfulness_score({"claims": 0, "unsupported": []}) is None


def test_calendar_tool_result_is_not_mock():
    from app.core.answers import answer_from_results
    from evals.answer_checks import contains_mock

    calendar = {"data_source": "official_static", "calendar_url": "u", "mid_term_exams": ["a", "b"],
                "end_term_exams": ["c", "d"], "re_exam": ["e", "f"], "holidays": []}
    results = {"academics.calendar": calendar}
    assert not contains_mock(results)
    assert "end-terms c to d" in answer_from_results("when are end sem exams", results)
