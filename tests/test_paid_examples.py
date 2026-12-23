"""Paid-only sales examples (owner 2026-12-22: only clients who paid, no noise; docs/PRD_GAPS.md)."""
from backend.database.retrieval_store import PAID_OUTCOMES, RetrievalSQLStore
from backend.sales_memory.paid_examples import build_examples


def rec(*turns, **kw):
    return {"conv_id": "c1", "outcome": "won", "paid": 50.0, "items": ["Static Banner"],
            "messages": [{"r": "seller" if r == "S" else "customer", "t": i, "text": t} for i, (r, t) in enumerate(turns)], **kw}


def test_a_money_worry_and_its_answer_become_one_example():
    out = build_examples(rec(("C", "hi"), ("S", "hey, how is your stream going?"), ("C", "i love it but i'm broke"), ("C", "until i get paid friday"),
                             ("S", "No worries at all, take your time."), ("S", "Which day works for you?")))
    assert len(out) == 1
    e = out[0]
    assert e["scenario"] == "price objection" and e["outcome"] == "closed" and e["product"] == "Static Banner" and e["conversation_id"] == "c1"
    assert e["customer_message"] == "i love it but i'm broke\nuntil i get paid friday"
    assert e["agent_response"] == "No worries at all, take your time.\nWhich day works for you?"


def test_small_talk_is_noise():
    assert build_examples(rec(("C", "good and you?"), ("S", "Pretty good, just been gaming all day"))) == []


def test_pressure_guilt_fake_scarcity_and_fake_discounts_are_never_taught():
    for bad in ("only one slot left so please book it today", "it would really help me out a lot if you pay now",
                "I usually charge $80 but for you it is only $50 my friend", "I turned down two other clients for you"):
        assert build_examples(rec(("C", "let me think about it"), ("S", bad))) == [], bad


def test_amounts_are_hidden_so_an_old_price_is_never_reused():
    e = build_examples(rec(("C", "how much is a banner?"), ("S", "A custom banner is $40 and changes are free, does that sound fair?")))[0]
    assert "40" not in e["agent_response"] and "[PRICE]" in e["agent_response"] and e["scenario"] == "price question"


def test_only_paid_chats_and_nothing_after_the_payment():
    turns = (("C", "how much is a banner?"), ("S", "Let me check what you need first, is it for twitch?"))
    assert build_examples(rec(*turns, paid=0)) == [] and build_examples(rec(*turns, outcome="lost")) == []
    after = build_examples(rec(("S", "Thanks mate i have received it!"), *turns))
    assert after == []


def test_the_search_uses_paid_chats_only():
    seen = {}

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, params): seen.update(sql=sql, params=params); return self
        def fetchall(self): return []
    store = RetrievalSQLStore.__new__(RetrievalSQLStore)
    store.pool, store.tenant = type("P", (), {"connection": lambda self: Conn()})(), "quixotic"
    store.sales_search([0.0], "m", frozenset(), 5)
    assert "outcome = ANY(%(paid)s)" in seen["sql"] and seen["params"]["paid"] == list(PAID_OUTCOMES) == ["closed", "partly paid"]


def test_payment_account_chatter_and_time_promises_are_noise():
    assert build_examples(rec(("C", "i sent it on cashapp"), ("S", "ok can you share me your username just to confirm it"))) == []
    assert build_examples(rec(("C", "how much for a logo?"), ("S", "sure thing, you will get the logo over email in 24hrs my friend"))) == []


def test_a_worried_client_example_must_show_care():
    q = ("C", "i don't have the money right now")
    assert build_examples(rec(q, ("S", "you said you can do it today so that is why i am asking you"))) == []
    assert len(build_examples(rec(q, ("S", "I totally understand, no rush at all, we can talk when it suits you")))) == 1


def test_look_alike_words_are_not_a_money_or_trust_worry():
    care = ("S", "Oh no worries at all my friend, I totally understand how that feels")
    for text in ("a bit stressed because a window broke", "had good dreams, even about the scammer", "we dont allow that, so many scammers around"):
        assert build_examples(rec(("C", text), care)) == [], text
    assert build_examples(rec(("C", "im scared of getting scammed since i dont know you"), care))[0]["scenario"] == "trust question"


def test_asking_for_the_rest_of_a_payment_is_not_selling():
    assert build_examples(rec(("C", "Not right now"), ("S", "Okay no worries at all, when can you do the remaining?"))) == []


def test_arguing_with_a_client_who_said_no_is_never_taught():
    for bad in ("come on, you're my friend, I completely understand but let me explain", "I understand, but at least hear me out on my options"):
        assert build_examples(rec(("C", "i don't have the money right now"), ("S", bad))) == [], bad
