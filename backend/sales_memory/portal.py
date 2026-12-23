"""Sales examples the Portal (Sales Hub) learned and sent (docs/PRD_GAPS.md "Maqsad in the seller extension"; not in the PRD).
The Portal already removed names and prices; everything is cleaned again here, because a client's name once slipped through."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Optional

from .anonymize import Anonymizer

# The Portal's group decides the department (owner 2026-11-06, design §6.4 G3); names as seeded in the departments table.
GROUP_DEPARTMENTS = {"fresh": "Sales - Fresh Seller", "upsell": "Sales - Upseller"}

LINK = re.compile(r"\b(?:https?://|www\.)\S+|\b[a-z0-9][a-z0-9\-]*(?:\.[a-z0-9\-]+)*\.(?:com|net|org|gg|tv|io|co|me|live|shop|store|xyz|dev|app|link|site|"
                  r"info|test|uk|pk|ly|be)\b(?:/\S*)?", re.I)
MENTION = re.compile(r"@[\w.\-]+")
_HANDLE = re.compile(r"(?<!\w)\w*[^\W_]_+[^\W_]\w*")                    # joined with "_": a channel or user name, never a normal word
_PRICE = re.compile(r"[$€£₨]\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:[$€£₨]|(?:usd|pkr|eur|gbp|dollars?|bucks|rupees?)\b)|\b(?:pkr|rs\.?|usd)\s?\d[\d,.]*", re.I)
_ANON = Anonymizer()


def normalise(text: str) -> str:
    """Full-width digits and signs become normal ones and invisible characters go, so neither can hide a name, link or price."""
    return "".join(c for c in unicodedata.normalize("NFKC", text or "") if unicodedata.category(c) != "Cf")


def clean_example(text: str) -> str:
    text = _ANON.clean(normalise(text))
    for rx, put in ((LINK, "[link]"), (MENTION, "[user]"), (_HANDLE, "[user]"), (_PRICE, "[price]")):
        text = rx.sub(put, text)
    return text.strip()


UNKNOWN_SELLER = 0.5                        # no score yet: between the best and the weakest, so a new seller is neither pushed nor buried


def seller_factor(score: Optional[float], weight: Optional[float]) -> float:
    return 1.0 if not weight else 1 - weight + weight * (UNKNOWN_SELLER if score is None else score)


def rank_examples(cases, now: datetime, half_life_days: float, so_far_weight: float, min_similarity: float, top_k: int,
                  seller_weight: Optional[float] = None) -> list:
    """similarity x kind x recency (design §6.2) x seller result: newer counts more, an old one never less than half."""
    def score(c):
        age = max(0.0, (now - c.moment_at).total_seconds() / 86400) if c.moment_at else 0.0
        return (c.similarity * (1.0 if c.win_kind != "so_far" else so_far_weight) * (0.5 + 0.5 * 0.5 ** (age / half_life_days))
                * seller_factor(c.seller_score, seller_weight))
    return sorted((c for c in cases if c.similarity >= min_similarity), key=score, reverse=True)[:top_k]
