"""Sales Hub conversation export: labelling + anonymisation (owner request 2026-12-21; docs/PRD_GAPS.md)."""
import json

from backend.sales_memory.saleshub_export import MAX_MESSAGES, build_record

CLIENT = {
    "id": 4242, "handle": "pixelqueen", "name_on_payment": "Maria Gonzalez", "email": "maria.g@example.com",
    "discord_id": "998877665544332211", "customer_code": "QX-7781", "status": "Sale", "lost_reason": None,
    "sold_on": "2026-03-10", "amount": "180.00", "seller_id": 17,
}


def msg(at, from_seller, body, author="pixelqueen", captured_by=17, att=0):
    return {"sent_at": at, "from_seller": from_seller, "author_name": author, "body": body,
            "captured_by_user_id": captured_by, "attachments_count": att}


def won_messages():
    return [
        msg("2026-03-08 10:00:00", 0, "hi, I saw your art. I'm Maria Gonzalez, mail me at maria.g@example.com"),
        msg("2026-03-08 10:02:00", 1, "Hey pixelqueen! What would you like made?", author="Ali Seller"),
        msg("2026-03-08 10:05:00", 0, "call me +1 415 555 0199 or join discord.gg/abcd123"),
        msg("2026-03-10 20:00:00", 1, "Sent the invoice, $180", author="Ali Seller"),
        msg("2026-03-12 09:00:00", 0, "thanks, files received!"),        # after the sale day -> cut
    ]


def test_won_record_cuts_after_sale_day_and_labels():
    rec = build_record(CLIENT, won_messages(), [{"stage": "Pricing pitched", "at": "2026-03-10 19:00:00"}], salt="s")
    assert rec["outcome"] == "won"
    assert rec["seller"] == "S17"
    assert rec["sale_amount"] == 180.0
    assert len(rec["messages"]) == 4
    assert [m["r"] for m in rec["messages"]] == ["customer", "seller", "customer", "seller"]
    assert rec["messages"][0]["t"] == 0 and rec["messages"][1]["t"] == 120
    assert rec["days_to_close"] == 2
    assert rec["stages"] == [{"stage": "Pricing pitched", "t": 205200}]


def test_no_personal_data_survives():
    rec = build_record(CLIENT, won_messages(), [], salt="s")
    dumped = json.dumps(rec).lower()
    for leak in ("pixelqueen", "maria", "gonzalez", "example.com", "415 555", "998877665544332211",
                 "qx-7781", "discord.gg/abcd123", "ali seller", "4242"):
        assert leak not in dumped, leak
    assert "[USER]" in rec["messages"][1]["text"]


def test_conv_id_is_salted_hash():
    a = build_record(CLIENT, won_messages(), [], salt="s1")["conv_id"]
    b = build_record(CLIENT, won_messages(), [], salt="s2")["conv_id"]
    assert a != b and len(a) == 16


def test_lost_record_uses_most_frequent_capturer_and_reason():
    client = dict(CLIENT, status="Lost", lost_reason="Price", sold_on=None, amount=None, seller_id=None)
    msgs = [msg("2026-01-01 10:00:00", 0, "how much?"),
            msg("2026-01-01 10:01:00", 1, "depends", author="A", captured_by=5),
            msg("2026-01-01 10:02:00", 1, "about $200", author="A", captured_by=5),
            msg("2026-01-01 10:03:00", 1, "?", author="B", captured_by=9)]
    rec = build_record(client, msgs, [], salt="s")
    assert rec["outcome"] == "lost" and rec["lost_reason"] == "Price" and rec["seller"] == "S5"
    assert rec["sale_amount"] is None and rec["days_to_close"] is None


def test_dead_statuses_are_not_won():
    for status in ("Blocked", "Unresponsive", "Skeptical of Scam"):
        rec = build_record(dict(CLIENT, status=status, sold_on=None, seller_id=None), won_messages(), [], salt="s")
        assert rec["outcome"] == "lost" and rec["status"] == status


def test_caps_messages_and_keeps_attachment_only_messages():
    msgs = [msg(f"2026-01-01 10:{i // 60:02d}:{i % 60:02d}", i % 2, "", att=1) for i in range(MAX_MESSAGES + 50)]
    rec = build_record(dict(CLIENT, sold_on="2026-02-01"), msgs, [], salt="s")
    assert len(rec["messages"]) == MAX_MESSAGES
    assert rec["messages"][0] == {"r": "customer", "t": 0, "text": "", "att": 1}
    assert rec["truncated"] is True


def test_known_names_from_other_clients_are_removed_but_common_words_kept():
    from backend.sales_memory.saleshub_export import KnownNames
    known = KnownNames(["Stephanie Ellison", "quiet_c0y0te", "Ashley Brown", "will smith", "ab"],
                       common_words={"will", "brown"})
    text = "my friend Stephanie Ellison and quiet_c0y0te said ashley will pay, brown color"
    out = known.clean(text)
    assert "stephanie" not in out.lower() and "c0y0te" not in out and "ashley" not in out.lower()
    assert "will pay" in out and "brown color" in out
    rec = build_record(CLIENT, [msg("2026-03-08 10:00:00", 0, text)], [], salt="s", known=known)
    assert "ashley" not in rec["messages"][0]["text"].lower()


def test_common_words_count_conversations_not_repeats():
    from backend.sales_memory.saleshub_export import common_words
    by_client = {1: [{"body": "dustin dustin dustin dustin the art"}],
                 2: [{"body": "the art is nice"}], 3: [{"body": "the price"}]}
    assert common_words(by_client, 2) == ["the", "art"]


def test_no_messages_returns_none():
    assert build_record(CLIENT, [], [], salt="s") is None
