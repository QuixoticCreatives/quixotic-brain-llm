"""The Maqsad buttons in the seller extension (docs/PRD_GAPS.md "Maqsad in the seller extension"; not in the PRD).

One client's live chat comes in, replies for the seller to copy go out. The button decides the task, never a classifier: a client's
words cannot switch it. The chat is data. Nothing is sent to the client by us and nothing of the chat is stored."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Optional, Sequence
from uuid import UUID

from ..generation.tasks import Task, run_translation
from ..sales_memory.portal import LINK, MENTION, normalise, rank_examples
from .ask import _FORBIDDEN_IN_GUIDANCE, CHECK_WITH_TEAM

LABEL = "From past sales, not official policy"
CANDIDATES = 50                      # design §6.2: ranked from the 50 closest
CHAT_WORDS = 8000                    # same limit as a Maqsad chat's memory (backend/api/v1/ask.py); the newest lines are kept
_TASKS = {"suggest": "client_reply", "client_wants": "feedback_explain", "greeting": "greeting", "ideas": "artwork_ideas", "ask": "other"}
_ASK = {
    "suggest": "What should I send this client now? Answer their newest message, using everything they said in the chat.",
    "client_wants": "What does this client want right now, and how do they feel? Say it in a few short lines.",
    "greeting": "Write three different first messages to start a friendly chat with someone new on Discord.",
    "ideas": "Give three artwork ideas for this client, based on what they said in the chat.",
}
_HEADING = re.compile(r"^\s*(?:#+\s*)?(?:\*\*)?\s*option\s*\d+\b.*$", re.I)


@dataclass
class Assist:
    options: list[str] = field(default_factory=list)
    answer: Optional[str] = None
    examples_used: list[str] = field(default_factory=list)
    label: Optional[str] = None
    language: str = "unknown"
    confidence: Optional[str] = None
    score: Optional[float] = None
    found: bool = False


def split_answer(text: str) -> tuple[list[str], Optional[str]]:
    """The '>>' lines are messages to copy; the rest, without the 'Option N' headings, is a note for the seller."""
    options, rest = [], []
    for line in text.splitlines():
        if line.lstrip().startswith(">>"):
            options.append(line.lstrip()[2:].strip())
        elif not _HEADING.match(line):
            rest.append(line)
    note = re.sub(r"\n{3,}", "\n\n", "\n".join(rest)).strip()
    return [o for o in options if o], note or None


def _ideas(text: str) -> list[str]:
    out, title = [], ""
    for block in re.split(r"\n\s*\n", text.strip()):
        block = block.replace("**", "").strip()
        if len(block.split()) <= 8 and "\n" not in block and not block.endswith((".", "!", "?")):
            title = block
        elif block:
            out.append(f"{title}\n{block}" if title else block)
            title = ""
    return out


_N = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|forty|fifty|a few|a couple(?: of)?)"
# Promises written in words. Dropped even when a passage has the same word: "we never give a discount" must not approve one.
_WORD_PROMISE = re.compile(
    r"\bdiscounts?\b|\brefunds?\b|\bmoney back\b|\bpayment plans?\b|\binstal+ments?\b|\bhalf (?:the )?(?:price|now|up ?front|first|later|off)\b"
    r"|\bpay(?:ing)?\b[^.!?]{0,25}\b(?:parts?|half|halves|later)\b|\bper ?cent\b|\b(?:\d+|" + _N + r") (?:bucks|dollars?|off)\b"
    r"|\bfor free\b|\b(?:it'?s|its|is|be|totally|completely) free\b(?! (?:to|later|now|today|tonight|tomorrow|time))|\bfree (?:logo|art\w*|revisions?|sketch|sample|emotes?|of charge)\b"
    r"|\b(?:ready|done|finished|delivered?|have it)\b[^.!?]{0,20}\b(?:today|tonight|tomorrow|" + _N + r" (?:minutes?|hours?|days?|weeks?))\b", re.I)
_HONEST = re.compile(r"\b(?:can'?t|cannot|can not|won'?t|don'?t want to)\s+(?:really\s+|just\s+)?(?:promise|confirm|say|offer|give|agree|guarantee)\b"
                     r"|\b(?:check|ask|confirm|talk)\b[^.!?]{0,20}\b(?:team|lead|manager)\b", re.I)
_CLAUSE = re.compile(r"[.!?;\n]+|\s+(?:but|so|and then)\s+", re.I)


def scrub_option(text: str, knowledge) -> Optional[str]:
    """A message with a link, a mention, or a price, percentage or time promise that no approved passage states is not offered at all."""
    plain = normalise(text)
    if LINK.search(plain) or MENTION.search(plain):
        return None
    if any(_WORD_PROMISE.search(c) and not _HONEST.search(c) for c in _CLAUSE.split(plain.replace("’", "'"))):
        return None                                  # "I can't promise a discount, I'll check with my team" stays
    approved = " ".join(c.text or "" for c in knowledge).lower()
    if any(m.group(0).lower() not in approved for m in _FORBIDDEN_IN_GUIDANCE.finditer(plain)):
        return None
    return text


def _clean_note(text: Optional[str]) -> Optional[str]:
    return MENTION.sub("[user]", LINK.sub("[link]", normalise(text))).strip() or None if text else None


def _newest(chat: Sequence[dict]) -> list[dict]:
    kept, words = [], 0
    for line in reversed(chat):
        words += len(line["text"].split())
        if kept and words > CHAT_WORDS:
            break
        kept.append(line)
    return kept[::-1]


def assist(service, *, button: str, department_id: UUID, levels: frozenset[str], kinds: tuple[str, ...], knobs: dict,
           chat: Sequence[dict] = (), step: Optional[dict] = None, question: Optional[str] = None, text: Optional[str] = None,
           language: Optional[str] = None, asker: Optional[dict] = None, recheck=None, now: Optional[datetime] = None) -> Assist:
    search, gen = service.search, service.generator
    if button == "translate":
        out, _, _ = run_translation(gen, search.language.detect, text.strip(), "auto")
        return Assist(answer=out, language=search.language.detect(text), found=True)
    chat, scope = _newest(chat), frozenset({department_id})
    client_said = " ".join(m["text"] for m in [m for m in chat if m["from"] == "client"][-3:])
    asked = question or _ASK[button]
    about = " ".join(x for x in (question, client_said) if x) or (step or {}).get("current") or asked
    found = search.search(about, scope, levels)
    cases = []
    if button != "greeting" and found.embedding is not None:
        near = search.store.portal_search(found.embedding, search.embedder.name, scope, kinds, CANDIDATES)
        cases = rank_examples(near, now or datetime.now(timezone.utc), knobs["half_life_days"], knobs["so_far_weight"], knobs["min_similarity"], knobs["top_k"],
                              service.settings.sales_seller_weight)
    if language == "roman_urdu":
        asked += " Write your answer in Roman Urdu."
    found.query = search.language.process(asked)                 # the seller's request, not the client's words, is the question
    if language == "roman_urdu":
        found.query = replace(found.query, language="roman_urdu")
    task = Task(task=_TASKS[button], count=3 if button in ("greeting", "ideas") else None)
    base = dict(confidence=found.confidence, confidence_score=found.confidence_score, query=found.query, retrieved=found.candidates)
    res = service._general(found, cases, [], asker, {}, recheck, base, task=task, client_chat=chat, step=step)
    knowledge = found.candidates if res.confidence in ("high", "medium") else []
    options, note = split_answer(res.answer)
    if button == "ideas" and not options:
        options, note = _ideas(res.answer), None
    if options:
        options = [o for o in options if scrub_option(o, knowledge)] or [CHECK_WITH_TEAM]
    return Assist(options=options, answer=_clean_note(note), examples_used=[c.source_id for c in cases if c.source_id], label=LABEL if cases else None,
                  language=found.query.language, confidence=res.confidence, score=res.confidence_score, found=res.found)
