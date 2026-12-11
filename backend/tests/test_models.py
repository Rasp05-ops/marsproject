import pytest
from pydantic import ValidationError

from app.models import AssistantRequest


def test_history_is_accepted():
    request = AssistantRequest(message="and dinner?", history=[{"role": "user", "text": "What's for lunch?"}])
    assert request.history[0].role == "user"


@pytest.mark.parametrize("body", [{"message": "hi", "api_key": "sk-x"}, {"message": "hi", "provider": "x"}, {"message": ""}])
def test_bad_requests_are_rejected(body):
    with pytest.raises(ValidationError):
        AssistantRequest(**body)
