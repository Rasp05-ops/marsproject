from app.core.schemas import clean_schema, gemini_schema


def test_optional_literal_becomes_enum():
    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "title": "Query"},
            "status": {"anyOf": [{"enum": ["available", "borrowed"], "type": "string"}, {"type": "null"}], "default": None},
        },
        "required": ["query"],
    }
    cleaned = clean_schema(schema)
    assert cleaned == {
        "type": "object",
        "properties": {"query": {"type": "string"}, "status": {"type": "string", "enum": ["available", "borrowed"]}},
        "required": ["query"],
    }
    assert gemini_schema(cleaned)["properties"]["status"]["type"] == "STRING"


def test_type_list_with_null():
    assert clean_schema({"type": ["integer", "null"]}) == {"type": "integer"}
