"""Top sellers first (owner 2026-12-23): sellers are compared by the share of ended chats that were paid, not by how many they sold.
docs/PRD_GAPS.md "Top sellers first, reviewed examples only". Made-up people only."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from backend.generation.prompt import build_user_prompt
from backend.models import AnswerContext, SalesCase
from backend.retrieval.ask import rank_by_seller
from backend.sales_memory.importer import parse_structured
from backend.sales_memory.paid_examples import build_examples
from backend.sales_memory.portal import rank_examples
from backend.sales_memory.saleshub_export import build_record, seller_scores
from tests.conftest import make_settings
from tests.fakes import FakeStore
from tests.test_retrieval import DEPT, LV, build

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


def ended(seller, paid, lost):
    return [{"id": f"{seller}w{i}", "seller_id": seller, "paid": 40, "dead": 0} for i in range(paid)] + \
           [{"id": f"{seller}l{i}", "seller_id": seller, "paid": None, "dead": 1} for i in range(lost)]


def case(name, sim=0.8, score=None):
    return SalesCase(uuid4(), name, "too expensive", "no worries", "closed", sim, win_kind="sale", moment_at=NOW - timedelta(days=1), seller_score=score)


# ---- the score ----
def test_share_of_paid_chats_beats_total_sales():
    busy, good = ended(1, 20, 80), ended(2, 10, 10)               # 20 sales out of 100 chats, 10 out of 20
    s = seller_scores(busy + good, {}, min_chats=20)
    assert s[2] == 1.0 and s[1] == pytest.approx(0.4)


def test_a_seller_with_few_chats_gets_no_score():
    s = seller_scores(ended(1, 1, 0) + ended(2, 5, 15), {}, min_chats=20)
    assert 1 not in s and s[2] == 1.0


def test_lost_chats_belong_to_whoever_wrote_most_of_them():
    lost = [{"id": f"c{i}", "seller_id": None, "paid": None, "dead": 1} for i in range(10)]
    writers = {f"c{i}": {7: 12, 8: 3} for i in range(10)}
    s = seller_scores(lost + ended(7, 10, 0) + ended(8, 20, 0), writers, min_chats=10)
    assert s == {7: 0.5, 8: 1.0}


def test_open_chats_do_not_count_and_a_full_refund_is_not_a_sale():
    still_open = [{"id": f"o{i}", "seller_id": 1, "paid": None, "dead": 0} for i in range(50)]
    refunded = [{"id": f"r{i}", "seller_id": 1, "paid": 0, "dead": 0} for i in range(10)]
    assert seller_scores(still_open, {}, min_chats=1) == {}
    s = seller_scores(still_open + refunded + ended(1, 10, 0) + ended(2, 20, 0), {}, min_chats=20)
    assert s == {1: 0.5, 2: 1.0}


def test_nobody_was_paid_or_nobody_is_known():
    assert seller_scores(ended(1, 0, 30), {}, min_chats=20) == {1: 0.0}
    assert seller_scores([], {}, min_chats=20) == {}
    assert seller_scores([{"id": "x", "seller_id": None, "paid": 5, "dead": 0}], {}, min_chats=1) == {}


# ---- the score travels with the example, the seller's name or id does not ----
def test_the_example_carries_the_score_but_not_the_seller():
    client = {"id": 5, "handle": "zed", "sold_on": "2026-12-02", "amount": 40, "paid": 40, "seller_id": 9}
    msgs = [{"sent_at": "2026-12-01 10:00:00", "from_seller": 0, "author_name": "zed", "body": "too expensive for me"},
            {"sent_at": "2026-12-01 10:01:00", "from_seller": 1, "author_name": "sam", "body": "No worries at all, take your time with it."}]
    rec = build_record(client, msgs, [], "salt", scores={9: 0.75})
    assert rec["seller_score"] == 0.75
    e = build_examples(rec)[0]
    assert e["seller_score"] == 0.75 and "seller" not in e and "S9" not in str(e)
    assert parse_structured(__import__("json").dumps([e]).encode())[0].seller_score == 0.75
    assert build_record(client, msgs, [], "salt")["seller_score"] is None


def test_a_score_outside_0_to_1_is_refused():
    with pytest.raises(ValueError):
        parse_structured(b'[{"customer_message": "hi", "seller_score": 7}]')


# ---- the ranking ----
def test_the_better_seller_comes_first_when_the_situations_are_alike():
    weak, new, top = case("weak", 0.82, 0.2), case("new", 0.80, None), case("top", 0.78, 1.0)
    order = lambda w: [c.scenario for c in rank_examples([weak, new, top], NOW, 90, 0.6, 0.3, 3, w)]
    assert order(0.3) == ["top", "new", "weak"] and order(None) == order(0) == ["weak", "new", "top"]
    assert [c.scenario for c in rank_by_seller([weak, new, top], 0.3)] == ["top", "new", "weak"]


def test_an_unrelated_example_of_a_top_seller_does_not_win():
    assert [c.scenario for c in rank_examples([case("fits", 0.9, 0.2), case("other", 0.5, 1.0)], NOW, 90, 0.6, 0.3, 2, 0.3)] == ["fits", "other"]
    assert [c.scenario for c in rank_examples([case("far", 0.29, 1.0)], NOW, 90, 0.6, 0.3, 2, 0.3)] == []


def test_the_normal_chat_puts_top_sellers_first_only_when_a_weight_is_set():
    from tests.fakes import cand
    cases = [case(f"weak{i}", 0.85, 0.1) for i in range(5)] + [case("top", 0.8, 1.0)]

    def names(**kw):
        ask, _, gen = build(FakeStore(vec=[cand(score=.95)], sales=cases), sales_history_enabled=True, historical_top_k=5, **kw)
        ask.ask("q", DEPT, levels=LV, include_sales_history=True, sales_department_ids=DEPT)
        return [c.scenario for c in gen.calls[-1][0].sales_cases]
    got = names(sales_seller_weight=0.3)
    assert got[0] == "top" and len(got) == 5
    assert "top" not in names()


def test_the_model_is_told_the_best_example_is_first():
    text = lambda c: build_user_prompt(AnswerContext(sales_cases=[c]), "q")
    assert "Best example first" in text(case("a", score=1.0)) and "Best example first" not in text(case("a"))


def test_a_weight_outside_0_to_1_is_refused():
    with pytest.raises(ValueError):
        make_settings(sales_seller_weight=1.5)
