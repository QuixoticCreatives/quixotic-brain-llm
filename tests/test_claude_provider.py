"""The Claude answer provider (stack decision "Gemini / OpenAI / Claude", docs/PRD_GAPS.md) with current models, which always think."""
from types import SimpleNamespace as NS

import pytest

from backend.generation.providers import ClaudeGenerator
from backend.models import AnswerContext

PNG = "data:image/png;base64,aGVsbG8="


def claude(monkeypatch, model="claude-opus-5-6", text="hi", stop="end_turn"):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    g, calls = ClaudeGenerator(model, 16000), []
    blocks = [NS(type="thinking", thinking="")] + ([NS(type="text", text=text)] if text else [])
    g._client = NS(messages=NS(create=lambda **k: calls.append(k) or NS(content=blocks, stop_reason=stop)))
    return g, calls


def test_short_tasks_leave_room_for_thinking_and_think_little(monkeypatch):
    g, calls = claude(monkeypatch)
    assert g.interpret_query("client paisay wapis mang raha") == "hi"
    assert calls[0]["max_tokens"] >= 4000 and calls[0]["output_config"] == {"effort": "low"}


def test_models_without_an_effort_setting_do_not_get_one(monkeypatch):
    g, calls = claude(monkeypatch, "claude-haiku-4-5")
    g.interpret_query("q")
    assert "output_config" not in calls[0]


def test_pasted_images_go_with_the_question(monkeypatch):
    g, calls = claude(monkeypatch)
    assert g.generate_answer(AnswerContext(knowledge=[], images=[PNG]), "what is written here?") == "hi"
    image, words = calls[0]["messages"][0]["content"]
    assert image == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "aGVsbG8="}}
    assert words["type"] == "text" and "what is written here?" in words["text"]
    assert calls[0]["max_tokens"] == 16000


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_no_text_is_an_error_never_an_empty_answer(monkeypatch, stop):
    g, _ = claude(monkeypatch, text="", stop=stop)
    with pytest.raises(RuntimeError, match=stop):
        g.generate_answer(AnswerContext(knowledge=[]), "q")
