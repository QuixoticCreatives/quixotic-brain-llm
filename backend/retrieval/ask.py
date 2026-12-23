"""Ask Brain orchestration — PRD §7 (flow), §11, §20, §29, §30, §32.

Authentication and the permission check happen before this service is called; it receives the
already-resolved department scope.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Sequence
from uuid import UUID

from ..config import Settings
from ..generation.base import GenerationProvider
from ..generation.prompt import MISSING_COMPANY_INFO, OFF_TOPIC
from ..generation.tasks import format_problems, run_translation, settle_task, task_instructions
from ..models import AnswerContext, Candidate
from ..sales_memory.portal import seller_factor
from .language import NormalizedQuery
from .search import SearchService, confidence_label

SELLER_CANDIDATES = 50               # same as the seller extension: ranked from the 50 closest (retrieval/assist.py)


def rank_by_seller(cases, weight: Optional[float]) -> list:
    """Owner 2026-12-23: how alike the situations are x the seller's result, best first."""
    return sorted(cases, key=lambda c: c.similarity * seller_factor(c.seller_score, weight), reverse=True)


# PRD §6 FR-CHAT-04: "If no verified answer is found: 'I couldn't find an approved answer in the company knowledge base.'
# Offer Report missing information." The exact wording is the PRD's; it is used for every case without approved evidence.
NOT_FOUND_TEXT = "I couldn't find an approved answer in the company knowledge base."
LOW_CONFIDENCE_TEXT = NOT_FOUND_TEXT
NOT_FOUND_ACTIONS = ["report_missing_information", "search_documents"]
LOW_CONFIDENCE_ACTIONS = NOT_FOUND_ACTIONS
# The answer model writes exactly this when the passages it was given do not answer the question (generation/prompt.py rule 3).
NO_APPROVED_ANSWER = "NO_APPROVED_ANSWER"
# Owner request (2026-10-08): an answer written only from past sales chats always starts with this line (PRD §19: keep
# historical correlation and official policy clearly distinguishable).
# MEASURED on 800 of the owner's chats: "hello" (0.97) and "thanks" (0.88) match chat lines more closely than real sales
# questions do (0.58-0.72), so similarity alone cannot decide; the answer model also confirms the chats are on topic.
NO_RELEVANT_HISTORY = "NO_RELEVANT_HISTORY"
HISTORY_ONLY_LABEL = ("Based on past sales chats, not an official Quixotic policy. "
                      "No approved policy or SOP covers this yet.")
# Owner decision 2026-10-21: a "what should I reply?" question with no policy and no matching past chat gets careful advice that
# follows the selling boundaries, always under this label, never with prices/discounts/deadlines (checked below), still a gap.
GENERAL_GUIDANCE = "GENERAL_GUIDANCE"
GENERAL_GUIDANCE_LABEL = ("General guidance, not company policy. No approved policy or past chat covers this yet; "
                          "check prices, discounts and deadlines with your team lead.")
_FORBIDDEN_IN_GUIDANCE = re.compile(r"[$€£₨]|\bPKR\b|\bRs\.?\s*\d|\d+\s*%|\b\d+\s*(?:day|days|hour|hours|week|weeks)\b"
                                    r"|\bdollars?\b", re.I)
_OFFERS = re.compile(r"\b(?:offer|give|provide|apply|process|start|issue)\w*\s+(?:you\s+|a\s+|an\s+|the\s+|some\s+|your\s+)*"
                     r"(?:discount|refund|price\s+cut|cheaper)", re.I)
# General assistant (owner 2026-10-21): money figures in a commercial context must come from approved knowledge. MEASURED on the
# server: asked "what discount can I give a returning client?" with no policy, the model once invented "5% off, $10-$25" tiers.
_MONEY = re.compile(r"\$\s?\d[\d,.]*|\d+(?:\.\d+)?\s?%|\bPKR\s?\d[\d,]*|\bRs\.?\s?\d[\d,]*|\b\d[\d,]*\s?(?:dollars?|rupees?)\b", re.I)
_COMMERCIAL = re.compile(r"discount|price|pricing|refund|fee|cost|rate|payment|upfront|commission|salary|package|deposit|charge",
                         re.I)
STRICT_RETRY_NOTE = ("\n\n(System check: do not state ANY price, amount, percentage, discount or fee figure. None is approved for "
                     "this. Say it is not in the company knowledge base and suggest confirming with the team lead.)")
SAFE_MISSING = ("That is not in the company knowledge base yet, so I can't give you a figure. Please confirm it with your team lead "
                "before telling the client.")


def _invented_money(text: str, knowledge, user_text: str = "") -> bool:
    """`user_text`: what the user wrote in this chat; figures they gave (e.g. "$40 is left") are facts of their case, not invented."""
    if not _COMMERCIAL.search(text):
        return False
    sources = [c.text or "" for c in knowledge] + [user_text]
    allowed = {m.group(0).replace(" ", "").lower() for t in sources for m in _MONEY.finditer(t)}
    return any(m.group(0).replace(" ", "").lower() not in allowed for m in _MONEY.finditer(text))


# Owner 2026-10-21 "for our office only": out-of-scope questions get this fixed reply (no gap, no model text).
OFF_TOPIC_TEXT = ("I'm Quixotic AI, the office assistant, so I only help with Quixotic work: client replies and sales, company "
                  "policies and SOPs, work messages and translation. What can I help you with at work?")
# Payment terms are company policy too (owner rule). MEASURED on the server: with no policy imported, gpt-5-nano kept offering
# "a payment plan", "milestones" and "pausing work" despite the prompt, so unapproved term offers are removed in code.
_TERMS = re.compile(r"payment plan|instal+ments?|milestones?|split (?:the )?(?:payment|work|invoice)|partial payment|"
                    r"paus\w* (?:the )?(?:work|project)|hold (?:the )?(?:work|project)|deposit|upfront|discount|refund|free revision|extra revisions?", re.I)
CHECK_WITH_TEAM = "Let me check the options with my team and get back to you shortly."
ASK_TEAM_LEAD = ("Payment plans, discounts and similar options are not in the company knowledge yet: ask your team lead "
                 "which options are approved.")


# QA 2026-10-25 (owner: never promise what nobody confirmed): measured on the server, gpt-5-mini kept offering "two quick orange
# variants", "a few custom idea sketches" and "I'll request priority for your order" despite the prompt rule. Such client
# messages are removed in code like unapproved payment terms (only the >> messages; advice to the employee stays).
_PROMISES = re.compile(r"\b(?:two|three|four|2|3|4|a few|a couple(?: of)?)"
                       r"\s+(?:quick\s+|free\s+|custom\s+|rough\s+)*(?:\w+\s+){0,2}(?:variants?|variations?|versions?|mock-?ups?|sketch(?:es)?|drafts?|previews?)\b|"
                       r"\b(?:quick|free|temporary)\s+(?:mock-?up|sketch|draft|preview|version)s?\b|\bprioriti[sz]e\b|\b(?:request|get|give)\s+(?:you\s+)?priority\b|\brush (?:order|delivery)\b", re.I)


def _unapproved_terms(text: str, knowledge, user_text: str = "", pattern=_TERMS) -> set:
    allowed = (" ".join((c.text or "") for c in knowledge) + " " + user_text).lower()     # the user's own facts count too
    return {m.group(0).lower() for m in pattern.finditer(text) if m.group(0).lower() not in allowed}


_PARAGRAPH_ASK = re.compile(r"\b(?:one|1|single|ek|a)\s+paragraph|paragraph\s+(?:each|form)|in\s+paragraphs?\b", re.I)
_HEADING = re.compile(r"^\s*(?:\*\*[^*]+\*\*:?\s*$|#+\s|(?:idea|concept|option)\s*\d+\b)", re.I)


def _as_paragraphs(question: str, text: str) -> str:
    """QA 2026-10-24 (QAI-04): when the user asks for paragraphs, each idea is ONE paragraph. Measured: asked for "one paragraph
    of 8-10 lines", gpt-5-mini put every sentence on its own line. Lines inside a block are joined; blank lines and headings
    ("**Idea 2**", "Option 3") still separate ideas. Lists and client messages are left alone."""
    if not _PARAGRAPH_ASK.search(question) or ">>" in text or re.search(r"^\s*(?:[-•]|\d+[.)])\s", text, re.M):
        return text
    blocks, cur = [], []
    for line in text.splitlines():
        if not line.strip() or _HEADING.match(line):
            if cur:
                blocks.append(" ".join(cur))
                cur = []
            if line.strip():
                blocks.append(line.strip())
            continue
        cur.append(line.strip())
    if cur:
        blocks.append(" ".join(cur))
    return "\n\n".join(blocks)


# QA 2026-10-25 (image audit U3): the model wrote "(worked in past chats)" with no past chat behind it.
_PAST_CLAIM = re.compile(r"\s*\((?:this\s+)?(?:worked|works|closed)\s+in\s+(?:past|previous|earlier)\s+(?:chats?|conversations?|deals?)\)", re.I)


def _drop_term_offers(text: str, knowledge, user_text: str = "", pattern=_TERMS, advice: bool = True, min_messages: int = 2) -> str:
    """A client message (>>) offering an unapproved term is dropped together with its "Option N" heading; only if fewer than two
    messages would remain is one 'check with my team' message added. Advice to the user that offers such a term (any other
    line, e.g. '- Offer a payment plan') becomes one 'ask your team lead' line. 'Why:' lines are kept."""
    # QA 2026-10-25: headings come as "**Option 3 - ...**" too; a dropped message takes its bold heading with it
    # QA 2026-10-25: the "What they're asking" bullets only describe the client's request ("asks for a discount"), so they stay.
    out, tip_done, dropped, skip_msg, asks = [], False, False, False, False
    for line in text.splitlines():
        stripped = line.lstrip()
        if "what they" in stripped.lower() and "asking" in stripped.lower():
            asks = True
        elif asks and not stripped.startswith(("- ", "* ", "• ")):
            asks = False
        if asks:
            out.append(line)
            continue
        if re.match(r"(?:\*\*)?option\s*\d", stripped, re.I) and _unapproved_terms(line, knowledge, user_text, pattern):
            skip_msg = dropped = True                        # "Option 2 - Payment plan": heading and its message go
            continue
        if skip_msg and stripped.startswith(">>"):
            skip_msg = False
            continue
        skip_msg = False
        if (stripped.lower().startswith("why:") or not _unapproved_terms(line, knowledge, user_text, pattern)
                or (not advice and not stripped.startswith(">>"))):
            out.append(line)
        elif stripped.startswith(">>"):
            dropped = True
            if out and re.match(r"\s*(?:\*\*)?option\s*\d", out[-1], re.I):
                out.pop()                                     # its heading goes with it
        elif not tip_done:
            out.append(f"- {ASK_TEAM_LEAD}")
            tip_done = True
    if dropped and sum(l.lstrip().startswith(">>") for l in out) < min_messages:
        why = next((i for i, l in enumerate(out) if l.lstrip().lower().startswith("why:")), len(out))
        out.insert(why, f">> {CHECK_WITH_TEAM}")
    n = 0                                                     # renumber the remaining options 1, 2, 3
    for i, l in enumerate(out):
        m = re.match(r"(\s*(?:\*\*)?option\s*)\d+(.*)", l, re.I)
        if m:
            n += 1
            out[i] = f"{m.group(1)}{n}{m.group(2)}"
    return "\n".join(out)


# "translate into roman urdu: <text>" when the router did not copy the text out
_TRANSLATE_ASK = re.compile(r"^\s*(?:please\s+)?(?:translate|isko|is\s+ko)\b[^:]{0,60}:\s*", re.I)


def _task_verbosity(task) -> str:
    """The GPT-5 verbosity setting for the routed task: a requested length or a detailed concept needs room, a greeting or one
    short reply does not ('' = the default rules in providers._verbosity)."""
    if task is None:
        return ""
    wr = task.word_range
    if wr:
        return "low" if wr[1] <= 60 else "medium" if wr[1] <= 170 else "high"
    if task.detailed:
        return "high"
    if task.task == "artwork_ideas":
        return "medium"
    if task.task in ("greeting", "feedback_summary"):
        return "low"
    return ""


SUCCESSFUL_OUTCOME = "closed"        # §16.2 example outcome value; PRD defines no other success rule


def order_by_priority(chunks: list[Candidate], tiers: dict[str, int]) -> list[Candidate]:
    """§20 hierarchy. Tier numbers per document_type come from configuration (the PRD names the
    tiers, not the mapping). Unmapped types sit between tier 3 and the historical tier 4; with no
    mapping configured the reranker order is kept."""
    if not tiers:
        return chunks
    return sorted(chunks, key=lambda c: tiers.get(c.document_type or "", 3.5))      # stable sort


def source_of(c: Candidate) -> dict:
    """PRD §6 FR-CHAT-04 citations: document title, relevant section and effective/updated date, plus the version (AT-03)."""
    return {"title": c.title, "section": c.section, "version": c.version, "document_id": str(c.item_id), "version_id": str(c.version_id),
            "updated": c.updated_at.isoformat() if c.updated_at else None}


# Owner 2026-11-14: image creation removed from Quixotic AI.
IMAGES_OFF_TEXT = ("Image creation is not available in Quixotic AI. I can describe the design in words instead: "
                   "tell me what it is for and I'll write a clear brief for the designer.")


@dataclass
class AskResult:
    answer: str
    confidence: str
    confidence_score: Optional[float]
    found: bool                                           # False -> a "failed question" (§35)
    sources: list[dict] = field(default_factory=list)
    historical_cases: Optional[dict] = None               # §30 "17 similar cases / 12 successful outcomes"
    actions: list[str] = field(default_factory=list)
    web_sources: list[dict] = field(default_factory=list)  # owner 2026-10-24 Web Search: [{title, url}]
    task: Optional[str] = None                                 # V2 2026-10-26: the routed task (generation/tasks.py)
    query: Optional[NormalizedQuery] = None
    retrieved: list[Candidate] = field(default_factory=list)


NON_ENGLISH = ("roman_urdu", "urdu", "mixed")


class AskService:
    def __init__(self, search: SearchService, generator: GenerationProvider, settings: Settings) -> None:
        self.search, self.generator, self.settings = search, generator, settings

    def _interpret(self, question: str, history: Sequence[tuple[str, str]]) -> str:
        """PRD §23 'semantic interpretation': for Urdu / Roman Urdu / mixed questions and for follow-ups in a chat; a first English
        question needs no extra call, so it stays fast."""
        if not self.settings.query_interpretation or not hasattr(self.generator, "interpret_query"):
            return ""
        # A follow-up inside a chat ("what should I say to Ali if he still refuses?") is restated as a standalone query using
        # the chat so far, in any language. MEASURED on the owner's first chats: without it this 10-word follow-up found nothing.
        if not history and self.search.language.detect(question) not in NON_ENGLISH:
            return ""
        return self.generator.interpret_query(question, list(history)[-1:]) or ""

    def ask(self, question: str, department_ids: frozenset[UUID], include_sales_history: bool = False,
            sales_department_ids: frozenset[UUID] = frozenset(), levels: frozenset[str] = frozenset(),
            history: Sequence[tuple[str, str]] = (), asker: Optional[dict] = None,
            preferences: Optional[dict] = None, recheck=None, web_search: bool = False,
            images: Sequence[str] = (), images_earlier: bool = False) -> AskResult:
        """`history`: earlier (question, answer) pairs of the same chat, oldest first. Used only to understand what a short
        follow-up refers to, never as a source of facts. `recheck(version_ids) -> still allowed ids` re-checks permissions and
        publication right before the answer is returned (PRD §8 "Recheck permissions before providing the final source/answer")."""
        previous = history[-1][0] if history else None
        interpretation = self._interpret(question, history)
        out = self.search.search(question, department_ids, levels, previous_question=previous,
                                 extra_search_text=interpretation)
        base = dict(confidence=out.confidence, confidence_score=out.confidence_score, query=out.query,
                    retrieved=out.candidates)
        min_sim, weight = self.settings.sales_history_min_similarity, self.settings.sales_seller_weight
        cases = []
        if (self.settings.sales_history_enabled and (include_sales_history or min_sim is not None)   # owner: OFF (2026-10-17)
                and sales_department_ids and out.embedding is not None):
            cases = self.search.store.sales_search(out.embedding, self.search.embedder.name,
                                                   sales_department_ids,
                                                   max(SELLER_CANDIDATES, self.settings.historical_top_k) if weight else self.settings.historical_top_k)
            if min_sim is not None:
                cases = [c for c in cases if c.similarity >= min_sim]
            if weight:
                cases = rank_by_seller(cases, weight)[:self.settings.historical_top_k]
        images = list(images)                                                   # owner 2026-10-24: pasted images (per request)
        earlier = bool(images) and images_earlier                                 # QA 2026-10-25: follow-up about an earlier image
        if web_search:                                                           # owner 2026-10-24: user switched Web Search on
            return self._web(out, history, asker, preferences, recheck, base, images, earlier)
        if getattr(self.settings, "general_assistant", False):                   # owner 2026-10-21: ChatGPT-like assistant
            return self._general(out, cases, history, asker, preferences, recheck, base, images, earlier)
        if not out.candidates or out.confidence == "low":
            return self._fallback(out, cases, min_sim, history, asker, preferences, base)

        context = AnswerContext(knowledge=order_by_priority(out.candidates, self.settings.priority_tiers),
                                sales_cases=cases, history=list(history),
                                asker=asker or {}, preferences=preferences or {})
        answer = (self.generator.generate_answer(context, out.query.original) or "").strip()
        if not answer or NO_APPROVED_ANSWER in answer:   # empty reply (bug review 2026-11-24) or the passages do not answer it: past chats / careful guidance / exact reply
            return self._fallback(out, cases, min_sim, history, asker, preferences, base)
        if recheck is not None:
            used = {c.version_id for c in context.knowledge}
            allowed = recheck(used)
            if not allowed:                           # everything it used was unpublished or became off-limits meanwhile
                return AskResult(answer=NOT_FOUND_TEXT, found=False, actions=NOT_FOUND_ACTIONS, **base)
            if len(allowed) < len(used):              # answer again from what is still allowed only
                context.knowledge = [c for c in context.knowledge if c.version_id in allowed]
                answer = (self.generator.generate_answer(context, out.query.original) or "").strip()
                if not answer or NO_APPROVED_ANSWER in answer:
                    return AskResult(answer=NOT_FOUND_TEXT, found=False, actions=NOT_FOUND_ACTIONS, **base)
        hist = ({"similar": len(cases), "successful": sum(c.outcome == SUCCESSFUL_OUTCOME for c in cases)}
                if cases else None)
        seen, sources = set(), []
        for c in context.knowledge:
            key = (c.version_id, c.section)
            if key not in seen:
                seen.add(key)
                sources.append(source_of(c))
        return AskResult(answer=answer, found=True, sources=sources, historical_cases=hist, **base)

    @staticmethod
    def _images_off(out, task=None) -> AskResult:
        """Owner 2026-11-14: Quixotic AI no longer creates images. A fixed reply; no model call, nothing drawn."""
        return AskResult(answer=IMAGES_OFF_TEXT, found=True, confidence="general", confidence_score=out.confidence_score,
                         query=out.query, retrieved=out.candidates, task="image" if task is not None else None)

    def _web(self, out, history, asker, preferences, recheck, base, images=(), earlier=False) -> AskResult:
        """Web Search on: current web results (OpenAI web_search tool) + permitted company knowledge for Quixotic's own facts."""
        if not getattr(self.settings, "web_search_enabled", False):
            raise RuntimeError("Web Search is not enabled on this server.")
        knowledge = order_by_priority(out.candidates, self.settings.priority_tiers) if out.candidates and out.confidence != "low" else []
        if knowledge and recheck is not None:
            allowed = recheck({c.version_id for c in knowledge})
            knowledge = [c for c in knowledge if c.version_id in allowed]
        context = AnswerContext(knowledge=knowledge, history=list(history), asker=asker or {}, preferences=preferences or {},
                                general_mode=True, web_search=True, user_language=getattr(out.query, "language", "") or "",
                                images=list(images), images_earlier=earlier)
        text, links = self.generator.generate_web_answer(context, out.query.original)
        if text.lstrip().upper().startswith("CREATE_IMAGE"):        # owner 2026-11-14: image creation removed
            return self._images_off(out)
        if not text.strip():
            return AskResult(answer=NOT_FOUND_TEXT, found=False, actions=NOT_FOUND_ACTIONS, **base)
        return AskResult(answer=text.strip(), found=True, confidence="web", confidence_score=out.confidence_score,
                         sources=[source_of(c) for c in knowledge][:3], web_sources=links, query=out.query, retrieved=out.candidates)

    def _general(self, out, cases, history, asker, preferences, recheck, base, images=(), earlier=False, task=None,
                 client_chat=(), step=None) -> AskResult:
        """`task`, `client_chat`, `step`: set by the seller extension's buttons (retrieval/assist.py), which fix the task themselves. General assistant: always answers. Permitted, published knowledge (filters applied before retrieval, §8/§10) and similar
        past chats are passed as context; weak matches are left out so they cannot mislead. A missing company fact is a gap (§9)."""
        knowledge = order_by_priority(out.candidates, self.settings.priority_tiers) if out.candidates and out.confidence != "low" else []
        if knowledge and recheck is not None:
            allowed = recheck({c.version_id for c in knowledge})
            knowledge = [c for c in knowledge if c.version_id in allowed]
        # V2 2026-10-26: route the latest message to its task first (owner priority: selected mode > latest instruction > chat).
        classify = getattr(self.generator, "classify_task", None)
        if task is None and classify is not None and getattr(self.settings, "task_routing", True):
            task = classify(out.query.original, list(history), bool(images))
            if task is not None:
                task = settle_task(task, out.query.original)
        if task is not None and task.task == "translation" and not images:
            return self._translate(out, task, preferences)
        if task is not None and task.task == "image":                  # owner 2026-11-14: image creation removed
            return self._images_off(out, task)
        context = AnswerContext(knowledge=knowledge, sales_cases=cases, history=list(history), asker=asker or {},
                                preferences=preferences or {}, general_mode=True,
                                user_language=getattr(out.query, "language", "") or "", images=list(images),
                                images_earlier=earlier, client_chat=list(client_chat), step=step,
                                task_rules=task_instructions(task) if task else "", verbosity=_task_verbosity(task))
        def formatted(text: str) -> str:              # requested format checked in code; one corrected rewrite
            problems = format_problems(task, text) if task else []
            if not problems:
                return text
            return self.generator.generate_answer(context, out.query.original + (
                f"\n\n(Your draft below broke the requested format: {'; '.join(problems)}. Rewrite it so it follows the ACTIVE "
                f"TASK format and length exactly; output only the rewritten answer.)\n<draft>\n{text}\n</draft>")).strip()

        text = formatted(self.generator.generate_answer(context, out.query.original).strip())
        single = task is not None and (task.task == "greeting" or (task.task == "client_reply" and (task.count == 1 or task.lines or task.words)))
        user_text = " ".join([out.query.original, *(h[0] for h in history)])
        recent_text = " ".join([out.query.original, *(h[0] for h in list(history)[-5:])])   # a term mentioned days ago does not unlock an offer
        if task is not None and task.task == "feedback_explain":      # telling the seller what the client asked for is not an offer
            user_text = recent_text = " ".join([user_text, *(m["text"] for m in client_chat)])
        money_text = f"{user_text} {((asker or {}).get('client') or {}).get('facts') or ''}"   # amounts the client told us; terms still need knowledge
        if not context.images and _invented_money(text, knowledge, money_text):   # figures in a pasted screenshot are the user's facts
            # QA V2 RT2: the strict retry is a fresh answer, so it goes through the same format check
            text = formatted(self.generator.generate_answer(context, out.query.original + STRICT_RETRY_NOTE).strip())
            if _invented_money(text, knowledge, money_text):
                text = f"{SAFE_MISSING}\n{MISSING_COMPANY_INFO}"
        if text.lstrip().upper().startswith("CREATE_IMAGE"):        # owner 2026-11-14: image creation removed
            return self._images_off(out, task)
        if text.startswith(OFF_TOPIC) or text.strip(" .") == OFF_TOPIC:
            return AskResult(answer=OFF_TOPIC_TEXT, found=True, confidence="general", confidence_score=out.confidence_score,
                             query=out.query, retrieved=out.candidates)
        text = re.sub(r"(?im)^\s*(?:line|step)\s*\d+\s*[:.)-]\s*", "", text)   # format labels are not for the reader
        keep = 1 if single else 2
        text = _drop_term_offers(text, knowledge, recent_text, min_messages=keep)   # payment plans, discounts ... only when knowledge allows
        text = _drop_term_offers(text, knowledge, recent_text, _PROMISES, advice=False, min_messages=keep)   # no promised variants, priority
        text = _as_paragraphs(out.query.original, text)                 # QAI-04: "one paragraph" means one paragraph
        if not any(c.outcome == SUCCESSFUL_OUTCOME for c in cases):     # QA 2026-10-25: no unbacked "worked in past chats"
            text = _PAST_CLAIM.sub("", text)
        missing = MISSING_COMPANY_INFO in text
        text = "\n".join(l for l in text.replace(MISSING_COMPANY_INFO, "").splitlines()).strip()
        for marker in (NO_APPROVED_ANSWER, NO_RELEVANT_HISTORY, GENERAL_GUIDANCE, OFF_TOPIC):
            text = text.replace(marker, "").strip()
        if not text:
            return AskResult(answer=NOT_FOUND_TEXT, found=False, actions=NOT_FOUND_ACTIONS, **base)
        seen, sources = set(), []
        for c in knowledge:
            key = (c.version_id, c.section)
            if key not in seen:
                seen.add(key)
                sources.append(source_of(c))
        hist = ({"similar": len(cases), "successful": sum(c.outcome == SUCCESSFUL_OUTCOME for c in cases)} if cases else None)
        return AskResult(answer=text, found=not missing, actions=NOT_FOUND_ACTIONS if missing else [],
                         confidence=out.confidence if knowledge else "general", confidence_score=out.confidence_score,
                         query=out.query, retrieved=out.candidates, sources=sources, historical_cases=hist,
                         task=task.task if task else None)

    def _translate(self, out, task, preferences) -> AskResult:
        """V2 issue 1: a translation request typed in chat uses the same checked translation as the Translate mode."""
        text = task.text_to_translate.strip() or _TRANSLATE_ASK.sub("", out.query.original).strip() or out.query.original
        translated, _, _ = run_translation(self.generator, self.search.language.detect, text, task.target_language or "auto",
                                           bool((preferences or {}).get("discord_slang")))
        return AskResult(answer=translated, found=True, confidence="general", confidence_score=out.confidence_score,
                         query=out.query, retrieved=out.candidates, task="translation")

    def _fallback(self, out, cases, min_sim, history, asker, preferences, base) -> AskResult:
        if cases and min_sim is not None:                                         # owner request: history-only answer
            res = self._history_only(out, cases, history, asker, preferences)
            if res is not None:
                return res
        if getattr(self.settings, "general_guidance", False):                    # owner 2026-10-21: careful reply advice
            res = self._guidance_only(out, history, asker, preferences)
            if res is not None:
                return res
        # PRD §6 FR-CHAT-04: no verified answer -> the exact sentence, offer Report missing information
        return AskResult(answer=NOT_FOUND_TEXT, found=False, actions=NOT_FOUND_ACTIONS, **base)

    def _guidance_only(self, out, history, asker, preferences) -> Optional[AskResult]:
        """Only for "what should I reply to the client?" questions (the model decides; anything else -> None). The text must
        start with GENERAL_GUIDANCE and contain no price, amount, percentage or time promise, else it is discarded (§1)."""
        context = AnswerContext(knowledge=[], sales_cases=[], history=list(history), asker=asker or {},
                                preferences=preferences or {}, guidance_only=True)
        text = self.generator.generate_answer(context, out.query.original).strip()
        if not text.startswith(GENERAL_GUIDANCE) or NO_APPROVED_ANSWER in text:
            return None
        body = text[len(GENERAL_GUIDANCE):].strip(" :\n")
        if not body or _FORBIDDEN_IN_GUIDANCE.search(body) or _OFFERS.search(body):
            return None
        return AskResult(answer=f"{GENERAL_GUIDANCE_LABEL}\n\n{body}", found=False, actions=NOT_FOUND_ACTIONS,
                         confidence="low", confidence_score=out.confidence_score, query=out.query, retrieved=out.candidates)

    def _history_only(self, out, cases, history, asker, preferences) -> Optional[AskResult]:
        """No approved knowledge matched: answer from similar past sales chats only, labelled as such. Still counted as a
        knowledge gap (found=False) so administrators see that a policy/SOP is missing (§35). Confidence comes from how close
        the past chats are, on the same vector thresholds as knowledge (§31). None when the answer model finds them off topic."""
        context = AnswerContext(knowledge=[], sales_cases=cases, history=list(history),
                                asker=asker or {}, preferences=preferences or {})
        text = self.generator.generate_answer(context, out.query.original)
        if NO_RELEVANT_HISTORY in text or NO_APPROVED_ANSWER in text:   # not about this question -> next fallback
            return None
        if _FORBIDDEN_IN_GUIDANCE.search(text) or _OFFERS.search(text):  # past chats never authorise prices/discounts/refunds (§1)
            return None
        answer = f"{HISTORY_ONLY_LABEL}\n\n{text}"
        top = max(c.similarity for c in cases)
        s = self.settings
        hist = {"similar": len(cases), "successful": sum(c.outcome == SUCCESSFUL_OUTCOME for c in cases)}
        return AskResult(answer=answer, found=False, historical_cases=hist, confidence_score=top,
                         confidence=confidence_label(top, s.confidence_vector_high, s.confidence_vector_medium),
                         query=out.query, retrieved=out.candidates)
