"""What separates won from lost Fresh Seller conversations — deterministic features only.

Owner request 2026-12-21 (docs/PRD_GAPS.md "Sales Hub conversation export"). Works on records produced by
`saleshub_export.build_record`. Reports aggregates only; no message text leaves these functions.
The keyword list and the "portfolio before price" signal are owner-reviewable choices, not PRD rules.
"""
from __future__ import annotations

import re
from collections import defaultdict
from statistics import median
from typing import Iterable, Optional

PRICE = re.compile(r"\$\s?\d|\d\s?(?:usd|dollars?|\$)\b|\b(?:price|pricing|cost|costs|budget|quote|invoice)\b",
                   re.IGNORECASE)
_PORTFOLIO_STAGE, _PRICE_STAGE = "Portfolio showcased", "Pricing pitched"


def _first_stage_t(stages: list[dict], name: str) -> Optional[int]:
    ts = [s["t"] for s in stages if s.get("stage") == name]
    return min(ts) if ts else None


def conversation_features(rec: dict) -> dict:
    msgs = rec.get("messages") or []
    seller = [m for m in msgs if m["r"] == "seller"]
    replies, waiting_since = [], None
    for m in msgs:                                    # seller reply time = first seller msg after a customer msg
        if m["r"] == "customer":
            waiting_since = m["t"] if waiting_since is None else waiting_since
        elif waiting_since is not None:
            replies.append(m["t"] - waiting_since)
            waiting_since = None
    first_price = next((i for i, m in enumerate(msgs, 1) if PRICE.search(m.get("text") or "")), None)
    stages = rec.get("stages") or []
    p_t, price_t = _first_stage_t(stages, _PORTFOLIO_STAGE), _first_stage_t(stages, _PRICE_STAGE)
    return {
        "messages": len(msgs),
        "seller_share": round(len(seller) / len(msgs), 3) if msgs else 0.0,
        "seller_questions": sum("?" in (m.get("text") or "") for m in seller),
        "median_seller_reply_s": median(replies) if replies else None,
        "first_price_msg": first_price,
        "portfolio_before_price": None if price_t is None else (p_t is not None and p_t <= price_t),
        "stages_reached": len({s.get("stage") for s in stages}),
        "attachments_sent": sum(m.get("att", 0) for m in seller),
    }


def _med(values: Iterable) -> Optional[float]:
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    if all(isinstance(v, bool) for v in vals):
        return round(sum(vals) / len(vals), 3)        # share of True
    return median(vals)


def compare(records: list[dict]) -> dict:
    """Median of each feature for won vs lost (share of True for yes/no features)."""
    by = defaultdict(list)
    for r in records:
        by[r["outcome"]].append(conversation_features(r))
    names = next(iter(by.values()))[0].keys() if by else []
    return {"counts": {k: len(v) for k, v in by.items()},
            "features": {n: {k: _med(f[n] for f in v) for k, v in by.items()} for n in names}}


def seller_ranking(records: list[dict], min_conversations: int = 10) -> list[dict]:
    """Win rate per seller over labelled conversations; sellers with too few conversations are left out."""
    tally = defaultdict(lambda: [0, 0])
    for r in records:
        if r.get("seller"):
            tally[r["seller"]][0] += 1
            tally[r["seller"]][1] += r["outcome"] == "won"
    rows = [{"seller": s, "conversations": n, "won": w, "win_rate": round(w / n, 3)}
            for s, (n, w) in tally.items() if n >= min_conversations]
    return sorted(rows, key=lambda r: (-r["win_rate"], -r["conversations"], r["seller"]))
