"""Owner 2026-12-22: each chat has its own memory for 7 days "so that it can understand everything" (before: about the last 1,000
words, owner 2026-10-21). The fixed refusal is not remembered as an answer."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from backend.api.v1.ask import CHAT_MEMORY_DAYS, CHAT_MEMORY_WORDS, OLD_CHAT_WORDS, USER_MEMORY_WORDS, _history
from backend.generation.base import AnswerContext
from backend.generation.prompt import build_user_prompt
from backend.retrieval.ask import NOT_FOUND_TEXT

CALLER = SimpleNamespace(key=None, principal=SimpleNamespace(user_id=uuid4()))


def _svc(messages):
    class Conv:
        def get(self, uid, cid): return {"messages": messages}
    return SimpleNamespace(conversations=Conv(), settings=SimpleNamespace(feedback_learning=False), ops=None)


def _pair(q, a, days=0.0, actions=None):
    at = datetime.now(timezone.utc) - timedelta(days=days)
    return [{"role": "user", "content": {"text": q}, "created_at": at},
            {"role": "assistant", "content": {"kind": "ask", "answer": a, "query_id": str(uuid4()), "actions": actions}, "created_at": at}]


def words(n): return " ".join(["w"] * n)


def size(h): return sum(len(x[0].split()) + len(x[1].split()) for x in h)


def test_everything_from_the_last_7_days_is_remembered():
    msgs = _pair("my client loves cats", "noted", days=6.5)
    for i in range(20):                                             # 20 x 200 words: far more than the old 1,000
        msgs += _pair(f"q{i} " + words(99), words(100), days=3)
    h = _history(_svc(msgs), CALLER, uuid4())
    assert CHAT_MEMORY_DAYS == 7 and len(h) == 21
    assert h[0][:2] == ("my client loves cats", "noted")


def test_older_than_7_days_keeps_only_the_short_memory():
    msgs = []
    for i in range(12):
        msgs += _pair(f"q{i} " + words(99), words(100), days=20)
    h = _history(_svc(msgs), CALLER, uuid4())
    assert 800 <= size(h) <= OLD_CHAT_WORDS == 1000 and h[-1][0].startswith("q11")
    assert len(_history(_svc(_pair("old", "x", days=20) + _pair(words(900), words(900), days=1)), CALLER, uuid4())) == 1


def test_a_huge_chat_is_bounded_and_the_users_own_words_last_longest():
    msgs = []
    for i in range(80):                                             # 80 x 400 words = 32,000
        msgs += _pair(f"fact{i} " + words(49), words(350), days=2)
    h = _history(_svc(msgs), CALLER, uuid4())
    assert CHAT_MEMORY_WORDS < size(h) + 400 and size(h) <= CHAT_MEMORY_WORDS + USER_MEMORY_WORDS
    assert h[-1][1] and h[0][0].startswith("fact0 ") and h[0][1] == ""      # first fact still known, its long answer is not


def test_the_fixed_refusal_is_not_remembered_as_an_answer():
    h = _history(_svc(_pair("refund?", "Not in the knowledge base yet.", actions=["report_missing_information"]) + _pair("hello", NOT_FOUND_TEXT)),
                 CALLER, uuid4())
    assert h[-1][:2] == ("hello", "") and h[-2][1] == "Not in the knowledge base yet."


def test_the_model_sees_how_old_a_message_is():
    h = _history(_svc(_pair("client gets paid friday", "ok", days=3.1) + _pair("and now?", "ok")), CALLER, uuid4())
    text = build_user_prompt(AnswerContext(knowledge=[], sales_cases=[], history=h), "what next?")
    assert "user [3 days ago]: client gets paid friday" in text and "user: and now?" in text


def test_another_chat_or_an_api_key_has_no_memory():
    svc = _svc(_pair("secret", "x"))
    assert _history(svc, CALLER, None) == []
    assert _history(svc, SimpleNamespace(key=object(), principal=CALLER.principal), uuid4()) == []
