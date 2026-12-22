"""Owner 2026-12-22: "natural, thoughtful, engaging, and personally relevant rather than transactional" (docs/PRD_GAPS.md)."""
import pytest

from backend.generation.prompt import CLIENT_VOICE, CONVERSATION_STYLE, system_prompt_for
from backend.generation.tasks import CLASSIFY_PROMPT, Task, task_instructions
from backend.models import AnswerContext


@pytest.mark.parametrize("rule", ["The person comes before the sale", "at most one question", "saying goodbye", "no art in any option",
                                  "Never use their sad day", "Never deny", "Do not repeat"])
def test_client_messages_follow_the_friend_first_rules(rule):
    assert rule in CLIENT_VOICE and rule in system_prompt_for(AnswerContext(general_mode=True))


def test_the_warm_art_touch_is_not_forced_on_a_goodbye_or_a_no():
    assert "saying goodbye" in CLIENT_VOICE.split("leave it out")[0].rsplit("When they", 1)[1]


def test_a_streamers_own_words_are_seen_as_a_client_message():
    client = CLASSIFY_PROMPT.split("- client_reply:")[1].split("- image:")[0]
    for sign in ("their own stream", "not wanting art", "goodbye"):
        assert sign in client
    assert "are you a bot" in CLASSIFY_PROMPT.split("- casual:")[1].split("- other:")[0]


def test_small_talk_with_the_assistant_does_not_always_push_work():
    text = task_instructions(Task(task="casual"))
    assert "then offer to help with work" not in text and "AI" in text


def test_reply_options_do_not_all_end_with_a_question():
    assert "at least one option has no question" in task_instructions(Task(task="client_reply"))


@pytest.mark.parametrize("mode", [{}, {"general_mode": True}, {"web_search": True}])
def test_the_owners_conversation_rules_are_in_every_mode(mode):
    text = system_prompt_for(AnswerContext(**mode))
    for rule in ("intelligent, empathetic and context-aware", "not like a scripted sales chatbot", "emotions, intentions, personality",
                 "genuine curiosity", "Remember earlier details", "Prioritise understanding the person over selling", "Respect boundaries",
                 "never pretend to be human", "rather than transactional"):
        assert rule in text, rule


def test_the_style_never_beats_the_safety_and_privacy_rules():
    text = " ".join(CONVERSATION_STYLE.split())
    assert "never label or guess their personality type" in text and "never change company facts" in text
