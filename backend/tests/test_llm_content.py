"""Provider response normalization tests (Gemini content blocks)."""

from types import SimpleNamespace

from app.llm.content import content_text, response_text


def test_content_text_handles_plain_string():
    assert content_text("  مرحبًا  ") == "مرحبًا"
    assert content_text("") == ""
    assert content_text(None) == ""


def test_content_text_joins_gemini_text_blocks_and_drops_metadata():
    response = SimpleNamespace(content=[
        {"type": "text", "text": "عدد الطلاب 120 طالبًا.", "extras": {"signature": "abc"}},
        {"type": "thinking", "text": "داخلي"},
        {"type": "text", "text": "موزعون على برنامجين."},
    ])

    text = response_text(response)

    assert text == "عدد الطلاب 120 طالبًا.\nموزعون على برنامجين."
    assert "signature" not in text
    assert "extras" not in text
    assert "داخلي" not in text


def test_content_text_handles_object_blocks_and_single_dict():
    block = SimpleNamespace(text="نص")
    assert content_text([block]) == "نص"
    assert content_text({"type": "text", "text": "نص"}) == "نص"
