"""Won-vs-lost conversation features and seller ranking (owner request 2026-12-21; docs/PRD_GAPS.md)."""
from backend.sales_memory.outcomes import compare, conversation_features, seller_ranking


def rec(outcome, seller="S1", msgs=None, stages=None):
    return {"outcome": outcome, "seller": seller, "stages": stages or [], "messages": msgs or [
        {"r": "customer", "t": 0, "text": "hello"},
        {"r": "seller", "t": 60, "text": "Hi! what do you need?"},
        {"r": "customer", "t": 200, "text": "a logo"},
        {"r": "seller", "t": 500, "text": "Here is our portfolio"},
        {"r": "seller", "t": 520, "text": "It would be $120"},
    ]}


def test_features_basic():
    f = conversation_features(rec("won", stages=[{"stage": "Portfolio showcased", "t": 500},
                                                 {"stage": "Pricing pitched", "t": 520}]))
    assert f["messages"] == 5
    assert f["seller_share"] == 0.6
    assert f["seller_questions"] == 1
    assert f["median_seller_reply_s"] == 180          # replies: 60, 300
    assert f["first_price_msg"] == 5                  # 1-based index of first price mention
    assert f["portfolio_before_price"] is True
    assert f["stages_reached"] == 2


def test_features_handle_no_price_and_empty():
    f = conversation_features(rec("lost", msgs=[{"r": "customer", "t": 0, "text": ""}]))
    assert f["first_price_msg"] is None and f["median_seller_reply_s"] is None
    assert f["portfolio_before_price"] is None and f["seller_share"] == 0.0


def test_price_mentions_detected():
    for text in ("$50", "50 usd", "the price is ok", "what's your budget", "costs 40 dollars"):
        f = conversation_features(rec("won", msgs=[{"r": "seller", "t": 0, "text": text}]))
        assert f["first_price_msg"] == 1, text
    assert conversation_features(rec("won", msgs=[{"r": "seller", "t": 0, "text": "nice priceless art"}]))["first_price_msg"] is None


def test_compare_reports_medians_per_outcome():
    out = compare([rec("won"), rec("won"), rec("lost", msgs=[{"r": "customer", "t": 0, "text": "hi"}])])
    assert out["counts"] == {"won": 2, "lost": 1}
    assert out["features"]["messages"] == {"won": 5, "lost": 1}


def test_seller_ranking_min_conversations_and_order():
    data = [rec("won", "S1"), rec("won", "S1"), rec("lost", "S1"),
            rec("won", "S2"), rec("lost", "S2"), rec("lost", "S2"),
            rec("won", "S3")]
    rank = seller_ranking(data, min_conversations=3)
    assert [r["seller"] for r in rank] == ["S1", "S2"]
    assert rank[0] == {"seller": "S1", "conversations": 3, "won": 2, "win_rate": 0.667}
