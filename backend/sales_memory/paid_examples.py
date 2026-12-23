"""Clean teaching examples from chats that ended in a real payment (owner 2026-12-22; choices in docs/PRD_GAPS.md).

Input: records of `saleshub_export.py --paid-only` (anonymised, paid, before the sale). Output: PRD §16.2 records for the structured
import. Only the moments that decide a sale are kept; small talk is noise. Replies that use pressure, guilt, fake scarcity or a made-up
"usual price" are left out even though the client paid (owner's selling boundaries, 2026-10-21)."""
from __future__ import annotations

import re

from .saleshub_export import is_quality

_AMOUNT = re.compile(r"[$€£]\s?\d[\d,.]*(?:\s?-\s?[$€£]?\d+)?|\b\d+\s?(?:usd|dollars?|bucks|euros?|\$)", re.I)
_MOMENTS = [(name, re.compile(p, re.I)) for name, p in (
    ("price objection", r"can'?t afford|too expensive|out of my (?:budget|range)|\b(?:i'?m|i am|being|so|kinda|too) (?:\w+ )?broke\b|no money|don'?t have (?:the |any |enough )?(?:money|funds)|"
                        r"(?:get|got|getting) paid|payday|pay ?check|tight (?:on|right|budget)|on a budget"),
    ("needs time", r"let me think|think about it|maybe later|not right now|not looking (?:for|to)|some other time"),
    ("trust question", r"\b(?:get(?:ting)?|got|be(?:en|ing)?) ?scammed|\b(?:a|this) scam\b|(?:are you|is this|you) legit\b|are you (?:a )?(?:bot|real|ai)\b|do you use ai|how (?:do|can) i (?:know|trust)|what if i don'?t like"),
    ("price question", r"how much|\bprices?\b|\bpricing\b|\bcosts?\b|your rates?"),
    ("closing (upfront payment)", r"how (?:do|can|should) i pay|(?:what|which|other) (?:payment )?methods?\b|payment (?:plan|option)s?|do you (?:take|accept)"),
    ("idea proposal", r"\bi (?:want|need|was thinking|would like|'?d like|'?d love)\b.*\b(?:logo|banner|overlay|emotes?|panels?|character|pfp|art|screens?)\b"))]
_BAD = re.compile(r"\bcome on\b|hear me out|don't even hear|slots?\b.{0,20}\bleft|last (?:slot|spot|chance)|deadline|today only|hurry|turn(?:ed)? (?:\w+ ){0,3}down|other clients?|"
                  r"help(?:s|ing)? me|grateful if|means? a lot if|do me a favou?r|"
                  r"(?:usual(?:ly)?|normally|normal price)\b.{0,80}\d|first (?:order|time|work)\b.{0,80}(?:only|\d)|i promise|trust me|"
                  r"\b\d+\s?(?:-\s?\d+\s?)?(?:hrs?|hours?|days?)\b|by (?:tomorrow|tonight)|\b(?:you said|asking you|the remaining)\b", re.I | re.S)
_CARE = re.compile(r"no (?:worries|problem|rush|pressure|stress)|(?:totally|completely|i|can) (?:get it|understand|respect)|understand|take your time|"
                   r"that'?s (?:totally |completely |all )?(?:ok(?:ay)?|fine|good)|don'?t (?:need to )?worry|sorry|whenever you|thank", re.I)
_NEEDS_CARE = ("price objection", "needs time", "trust question")
_PAID = re.compile(r"\b(?:i(?:'?ve| have)? (?:received|recieved|got) (?:it|the payment|your payment)|payment (?:received|recieved))\b", re.I)
MAX_REPLY_MESSAGES, MAX_PER_CHAT = 3, 8


def _turns(messages: list[dict]) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for m in messages:
        text = (m.get("text") or "").strip()
        if not text or re.fullmatch(r"(?:\[[^\]]+\]\s*)+", text):          # sticker, GIF, link or file only
            continue
        if out and out[-1][0] == m["r"]:
            out[-1][1].append(text)
        else:
            out.append((m["r"], [text]))
    return out


def build_examples(rec: dict) -> list[dict]:
    if rec.get("outcome") != "won" or not (rec.get("paid") or 0) > 0:
        return []
    before = []
    for m in rec["messages"]:
        if m["r"] == "seller" and _PAID.search(m.get("text") or ""):
            break                                       # after the payment it is delivery, not selling
        before.append(m)
    out, turns = [], _turns(before)
    for (r1, asked), (r2, said) in zip(turns, turns[1:]):
        if r1 != "customer" or r2 != "seller":
            continue
        customer, reply = "\n".join(asked[-4:]), "\n".join(said[:MAX_REPLY_MESSAGES])
        scenario = next((n for n, p in _MOMENTS if p.search(customer)), None)
        if scenario is None or len(reply.split()) < 6 or _BAD.search("\n".join(said)):
            continue
        if scenario in _NEEDS_CARE and not _CARE.search(reply):
            continue
        out.append({"conversation_id": rec["conv_id"], "channel": "discord", "scenario": scenario, "sales_stage": scenario,
                    "customer_message": _AMOUNT.sub("[PRICE]", customer)[:1000], "agent_response": _AMOUNT.sub("[PRICE]", reply)[:1200],
                    "product": ", ".join(rec.get("items") or []) or None, "outcome": "closed",
                    "seller_score": rec.get("seller_score")})
    return out[:MAX_PER_CHAT]


def from_records(records: list[dict]) -> list[dict]:
    return [e for r in records if is_quality(r) for e in build_examples(r)]
