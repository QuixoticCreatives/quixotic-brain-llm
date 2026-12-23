"""Sales Hub -> anonymised, outcome-labelled Fresh Seller conversations.

Owner request 2026-12-21: learn from what top Fresh Sellers do in chats that closed vs chats that were lost.
The PRD has no section for importing Sales Hub data; scope, labels and limits are recorded in docs/PRD_GAPS.md
("Sales Hub conversation export"). No model is trained (PRD §15): the output only feeds offline analysis and,
after manager review, playbook notes.

Runs ON the Sales Hub server (stdlib only, read-only SELECTs) so personal data is removed before anything leaves it:
    sudo python3 saleshub_export.py --out /tmp/fresh_conversations.jsonl.gz [--paid-only] [--min-seller-chats N]
`anonymize.py` must sit next to this file. Customers and sellers are not named in the output: the conversation id is a
salted hash (salt discarded after the run) and sellers appear as `S<Sales Hub user id>`.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import secrets
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta
from typing import Iterable, Optional

try:
    from .anonymize import Anonymizer
except ImportError:                                  # running standalone on the server
    from anonymize import Anonymizer  # type: ignore

MAX_MESSAGES = 300                                   # implementation necessity: bounds outliers (one chat has 4,399)
PAID_MAX_MESSAGES = 1500                             # paid set: keep the ending, that is where the sale happens
MIN_MESSAGES, MIN_CUSTOMER_MESSAGES = 20, 5          # "quality" = a real two-way chat; owner-vetoable, docs/PRD_GAPS.md
DEAD_STATUSES = ("Lost", "Blocked", "Unresponsive", "Skeptical of Scam")
_TS = "%Y-%m-%d %H:%M:%S"
_EXTRA = {
    r"(?i)\b(?:https?://)?(?:discord\.gg|discord(?:app)?\.com/invite)/\S+": "[INVITE]",
    r"(?i)\b(?:https?://)?discord(?:app)?\.com/users/\d+": "[USER]",
    r"(?<!\d)\d{17,20}(?!\d)": "[ID]",               # Discord snowflake ids
    r"(?i)\b(?:https?://|www\.)\S+": "[LINK]",
    r"(?i)\b[\w\-]+(?:\.[\w\-]+)*\.(?:com|gg|tv|net|org|io|me|link|co|art|live|xyz)\b(?:/\S*)?": "[LINK]",
    r"\b([Mm]y name is|[Mm]y name's|[Nn]ame's|[Ii] am called)\s+\w+": r"\1 [USER]",
    r"\b([Cc]all me)\s+[A-Z]\w+": r"\1 [USER]",
    r"\$[A-Za-z]\w{2,}": "[USER]",                    # Cash App tags; "$45" stays
    r"(?i)\b\d{1,5}\s+(?:\w+\s+){1,2}(?:street|road|avenue|lane|drive|blvd|boulevard)\b": "[ADDRESS]",
}


def _ts(value: str) -> datetime:
    return datetime.strptime(str(value)[:19], _TS)


def _name_patterns(values: Iterable[Optional[str]]) -> dict[str, str]:
    """Whole-word patterns for every personal name/handle we know (and each name part of 3+ letters), so
    'Maria' is removed but 'quality' is not touched by a seller called 'Ali'."""
    terms: set[str] = set()
    for v in values:
        v = (v or "").strip()
        if not v:
            continue
        terms.add(v)
        if "@" in v:
            terms.add(v.split("@", 1)[0])
        terms.update(p for p in re.split(r"[\s._\-]+", v) if len(p) >= 3)
    pats = {}
    for t in sorted(terms, key=len, reverse=True):
        pats[r"(?i)(?<![\w])" + re.escape(t) + r"(?![\w])"] = "[USER]"
    return pats


_WORD = re.compile(r"\w+")


class KnownNames:
    """Second anonymisation pass: every name/handle Sales Hub knows (any client, any seller), so a customer who
    mentions ANOTHER customer is covered too. Each name part of 3+ letters is removed on its own unless it is one
    of `common_words` (the chats' most frequent words), so 'will' or 'brown' in normal sentences survive."""

    MAX_WORDS = 4

    def __init__(self, names: Iterable[Optional[str]], common_words: Iterable[str] = ()) -> None:
        common = {w.lower() for w in common_words}
        self._set: set[str] = set()
        for name in names:
            toks = _WORD.findall((name or "").lower())
            if not toks or len(toks) > self.MAX_WORDS:
                continue
            full = " ".join(toks)
            if len(full) >= 3 and full not in common:
                self._set.add(full)
            self._set.update(t for t in toks if len(t) >= 3 and t not in common)

    def __len__(self) -> int:
        return len(self._set)

    def clean(self, text: str) -> str:
        toks = list(_WORD.finditer(text))
        out, pos, i = [], 0, 0
        while i < len(toks):
            for n in range(min(self.MAX_WORDS, len(toks) - i), 0, -1):
                if " ".join(t.group(0).lower() for t in toks[i:i + n]) in self._set:
                    out.append(text[pos:toks[i].start()] + "[USER]")
                    pos, i = toks[i + n - 1].end(), i + n
                    break
            else:
                i += 1
        return "".join(out) + text[pos:]


def build_record(client: dict, messages: list[dict], stages: list[dict], salt: str,
                 known: Optional[KnownNames] = None, max_messages: int = MAX_MESSAGES,
                 scores: Optional[dict] = None) -> Optional[dict]:
    """One anonymised conversation. `messages` must be ordered by time. Returns None when nothing is left."""
    if not messages:
        return None
    sold_on = client.get("sold_on")
    won = bool(sold_on)
    cut = _ts(f"{sold_on} 00:00:00") + timedelta(days=1) if won else None
    kept = [m for m in messages if cut is None or _ts(m["sent_at"]) < cut]
    if not kept:
        return None
    truncated = len(kept) > max_messages
    kept = kept[:max_messages]

    authors = {m.get("author_name") for m in messages}
    anon = Anonymizer(extra_patterns={**_EXTRA, **_name_patterns(
        [client.get(k) for k in ("handle", "name_on_payment", "email", "customer_code", "discord_id")] + list(authors))})
    t0 = _ts(kept[0]["sent_at"])
    out_msgs = []
    for m in kept:
        item = {"r": "seller" if int(m.get("from_seller") or 0) else "customer",
                "t": int((_ts(m["sent_at"]) - t0).total_seconds()),
                "text": anon.clean(m.get("body") or "")}
        if known is not None:
            item["text"] = known.clean(item["text"])
        if int(m.get("attachments_count") or 0):
            item["att"] = int(m["attachments_count"])
        out_msgs.append(item)

    if won and client.get("seller_id"):
        seller = client["seller_id"]
    else:
        caps = Counter(m.get("captured_by_user_id") for m in messages if int(m.get("from_seller") or 0)) \
            or Counter(m.get("captured_by_user_id") for m in messages)
        caps.pop(None, None)
        seller = caps.most_common(1)[0][0] if caps else None

    out_stages = []
    for s in stages:
        at = _ts(s["at"])
        if cut is None or at < cut:
            out_stages.append({"stage": s["stage"], "t": int((at - t0).total_seconds())})

    return {
        "conv_id": hashlib.sha256(f"{salt}:{client['id']}".encode()).hexdigest()[:16],
        "outcome": "won" if won else "lost",
        "status": client.get("status"),
        "lost_reason": None if won else client.get("lost_reason"),
        "seller": f"S{seller}" if seller is not None else None,
        "seller_score": (scores or {}).get(seller),
        "sale_amount": float(client["amount"]) if won and client.get("amount") is not None else None,
        "days_to_close": (_ts(f"{sold_on} 00:00:00").date() - t0.date()).days if won else None,
        "paid": float(client["paid"]) if client.get("paid") is not None else None,
        "items": [i for i in (client.get("items") or "").split("|") if i],
        "truncated": truncated,
        "stages": out_stages,
        "messages": out_msgs,
    }


def seller_scores(ended: list[dict], writers: dict, min_chats: int) -> dict:
    """Owner 2026-12-23: good seller = the share of ended chats that were paid, not total sales. Best seller = 1, half that share = 0.5.
    `ended`: {id, seller_id, paid, dead}; `writers`: client id -> {user id: messages written}. A chat still open counts for nobody;
    a sale that was refunded in full counts as not paid. Sellers with fewer than `min_chats` ended chats get no score."""
    total, paid = Counter(), Counter()
    for c in ended:
        got = c.get("paid") is not None and float(c["paid"]) > 0
        if not got and not c.get("dead") and c.get("paid") is None:
            continue
        seller = c.get("seller_id") or max(writers.get(c["id"], {}).items(), key=lambda kv: kv[1], default=(None, 0))[0]
        if seller is not None:
            total[seller] += 1
            paid[seller] += got
    share = {s: paid[s] / n for s, n in total.items() if n >= min_chats}
    best = max(share.values(), default=0)
    return {s: round(v / best, 3) if best else 0.0 for s, v in share.items()}


def is_quality(rec: Optional[dict]) -> bool:
    """Owner 2026-12-22: only clients who really paid, and only a real two-way chat from before the sale."""
    msgs = (rec or {}).get("messages") or []
    return bool(rec and rec["outcome"] == "won" and (rec.get("paid") or 0) > 0 and len(msgs) >= MIN_MESSAGES
                and sum(m["r"] == "customer" for m in msgs) >= MIN_CUSTOMER_MESSAGES)


# ---- server side: read-only queries ---------------------------------------------------------------------------

_CLIENTS_SQL = """
with fo as (select * from (select client_id, sold_on, amount, seller_id,
            row_number() over (partition by client_id order by sold_on, id) rn
            from orders where order_type='fresh' and cancelled_at is null) x where rn = 1)
select json_object('id', c.id, 'handle', c.handle, 'name_on_payment', c.name_on_payment, 'email', c.email,
       'discord_id', c.discord_id, 'customer_code', c.customer_code, 'status', s.name, 'lost_reason', lr.name,
       'sold_on', fo.sold_on, 'amount', fo.amount, 'seller_id', fo.seller_id)
from clients c
join (select distinct client_id from client_chat_messages where recorded_by_kind='fresh' and deleted_at is null) cm
  on cm.client_id = c.id
left join fo on fo.client_id = c.id
left join client_statuses s on s.id = c.client_status_id
left join lost_reasons lr on lr.id = c.lost_reason_id
where fo.client_id is not null or s.name in ({dead})
   or exists (select 1 from client_lost_episodes l where l.client_id = c.id)
"""
# paid = money received minus refunds on the first fresh order; the chat history must be complete
_PAID_SQL = """
with fo as (select * from (select o.id oid, o.client_id, o.sold_on, o.amount, o.seller_id,
            (select sum(if(p.kind = 'refund', -abs(p.received_amount), p.received_amount)) from order_payments p
              where p.order_id = o.id) paid,
            row_number() over (partition by o.client_id order by o.sold_on, o.id) rn
            from orders o where o.order_type='fresh' and o.cancelled_at is null) x where rn = 1 and paid > 0)
select json_object('id', c.id, 'handle', c.handle, 'name_on_payment', c.name_on_payment, 'email', c.email,
       'discord_id', c.discord_id, 'customer_code', c.customer_code, 'status', s.name, 'lost_reason', null,
       'sold_on', fo.sold_on, 'amount', fo.amount, 'seller_id', fo.seller_id, 'paid', fo.paid,
       'items', (select group_concat(i.name separator '|') from order_sale_item oi join sale_items i on i.id = oi.sale_item_id
                 where oi.order_id = fo.oid))
from fo join clients c on c.id = fo.client_id left join client_statuses s on s.id = c.client_status_id
where exists (select 1 from client_chat_messages m where m.client_id = c.id and m.recorded_by_kind='fresh' and m.deleted_at is null)
  and exists (select 1 from client_chat_threads t where t.client_id = c.id and t.history_complete_at is not null)
"""
# every fresh chat with its result, for seller_scores(); same meaning of "paid" and "lost" as the two queries above
_ENDED_SQL = """
with fo as (select * from (select o.client_id, o.seller_id,
            (select sum(if(p.kind = 'refund', -abs(p.received_amount), p.received_amount)) from order_payments p
              where p.order_id = o.id) paid,
            row_number() over (partition by o.client_id order by o.sold_on, o.id) rn
            from orders o where o.order_type='fresh' and o.cancelled_at is null) x where rn = 1)
select json_object('id', c.id, 'seller_id', fo.seller_id, 'paid', fo.paid,
       'dead', if(s.name in ({dead}) or exists (select 1 from client_lost_episodes l where l.client_id = c.id), 1, 0))
from clients c
join (select distinct client_id from client_chat_messages where recorded_by_kind='fresh' and deleted_at is null) cm
  on cm.client_id = c.id
left join fo on fo.client_id = c.id left join client_statuses s on s.id = c.client_status_id
"""
_WRITERS_SQL = """
select json_object('c', client_id, 'u', captured_by_user_id, 'n', count(*)) from client_chat_messages
where recorded_by_kind='fresh' and deleted_at is null and from_seller = 1 and captured_by_user_id is not null
group by client_id, captured_by_user_id
"""
_MESSAGES_SQL = """
select json_object('client_id', client_id, 'sent_at', sent_at, 'from_seller', from_seller, 'author_name', author_name,
       'body', body, 'captured_by_user_id', captured_by_user_id, 'attachments_count', attachments_count)
from client_chat_messages where recorded_by_kind='fresh' and deleted_at is null and client_id in ({ids})
order by client_id, sent_at, id
"""
_STAGES_SQL = """
select json_object('client_id', e.client_id, 'stage', p.name, 'at', e.at, 'action', e.action)
from client_stage_events e join prospect_stages p on p.id = e.prospect_stage_id
where e.client_id in ({ids}) order by e.client_id, e.at, e.id
"""


_NAMES_SQL = """
select json_object('n', x) from (
  select handle x from clients union select name_on_payment from clients
  union select author_name from client_chat_messages union select name from users union select username from users
) t where x is not null and x <> ''
"""
COMMON_WORDS = 3000                                  # implementation necessity: words never treated as names


def common_words(messages_by_client: dict, n: int) -> list[str]:
    """The n words used in the most different conversations. Counting conversations (not repeats) keeps a
    customer's name, repeated inside their own chat, off this list."""
    df = Counter()
    for ms in messages_by_client.values():
        df.update({w for m in ms for w in _WORD.findall((m.get("body") or "").lower())})
    return [w for w, _ in sorted(df.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def _query(sql: str, database: str) -> list[dict]:
    res = subprocess.run(["mysql", "-N", "--raw", "--batch", database, "-e", sql],
                         check=True, capture_output=True, text=True)
    return [json.loads(line) for line in res.stdout.splitlines() if line.strip()]


def _chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--database", default="saleshub")
    ap.add_argument("--paid-only", action="store_true", help="only paid clients with a complete, real two-way chat")
    ap.add_argument("--min-seller-chats", type=int, help="score sellers with at least this many ended chats (no default: the owner decides)")
    args = ap.parse_args(argv)
    dead = ",".join(f"'{s}'" for s in DEAD_STATUSES)
    clients = _query(_PAID_SQL if args.paid_only else _CLIENTS_SQL.format(dead=dead), args.database)
    scores: dict = {}
    if args.min_seller_chats is not None:
        writers: dict = {}
        for w in _query(_WRITERS_SQL, args.database):
            writers.setdefault(w["c"], {})[w["u"]] = w["n"]
        scores = seller_scores(_query(_ENDED_SQL.format(dead=dead), args.database), writers, args.min_seller_chats)
    else:
        print("sellers are not scored: give --min-seller-chats", file=sys.stderr)
    msgs, stages = {}, {}
    for batch in _chunks(clients, 300):
        ids = ",".join(str(int(c["id"])) for c in batch)
        for m in _query(_MESSAGES_SQL.format(ids=ids), args.database):
            msgs.setdefault(m["client_id"], []).append(m)
        for s in _query(_STAGES_SQL.format(ids=ids), args.database):
            if str(s.get("action") or "").lower() not in ("remove", "removed", "undo", "unset", "del"):
                stages.setdefault(s["client_id"], []).append(s)
    known = KnownNames([r["n"] for r in _query(_NAMES_SQL, args.database)],
                       common_words=common_words(msgs, COMMON_WORDS))
    salt = secrets.token_hex(16)                       # never written anywhere: ids cannot be linked back
    counts = Counter(known_names=len(known), scored_sellers=len(scores))
    with gzip.open(args.out, "wt", encoding="utf-8") as fh:
        for c in clients:
            rec = build_record(c, msgs.get(c["id"], []), stages.get(c["id"], []), salt, known=known,
                               max_messages=PAID_MAX_MESSAGES if args.paid_only else MAX_MESSAGES, scores=scores)
            if args.paid_only and rec is not None and not is_quality(rec):
                counts["skipped_not_quality"] += 1
                continue
            if rec is None:
                counts["skipped_no_messages"] += 1
                continue
            counts[rec["outcome"]] += 1
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(json.dumps(dict(counts)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
