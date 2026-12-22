"""POST /v1/ask (PRD §37, §38) and POST /v1/search (PRD §39)."""
from __future__ import annotations

import re

import time
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from ...client_memory.discovery import build_guide, looks_upset, prompt_facts
from ...permissions.access import PermissionDenied, resolve_department_scope
from ...permissions.roles import P, can
from ...retrieval.ask import NOT_FOUND_TEXT
from ..deps import Caller, ai_budget, api_caller, get_services, resolve_caller
from ..services import Services
from .auth import clean_preferences, learned_hints
from .clients import _scope as client_scope, _store as client_store
from .gaps import record_gap
from .system import answers_paused

router = APIRouter(prefix="/v1", tags=["ask"])


MAX_QUESTION_CHARS = 4000     # implementation necessity: bounds embedding/LLM cost per request (docs/PRD_GAPS.md)



# Owner 2026-10-24: pasted images are read with the question, never stored. Kept here after image creation was removed (2026-11-14).
MAX_IMAGE_BYTES = 8 * 1024 * 1024           # implementation limit (docs/PRD_GAPS.md): per pasted image
_DATA_URL = re.compile(r"^data:image/(png|jpeg|jpg|webp|gif);base64,([A-Za-z0-9+/=]+)$")


def check_data_url(url: str) -> str:
    m = _DATA_URL.match(url or "")
    if not m:
        raise ValueError("images must be PNG, JPEG, WEBP or GIF")
    if len(m.group(2)) * 3 // 4 > MAX_IMAGE_BYTES:
        raise ValueError("each image must be 8 MB or smaller")
    return url


class _Question(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)

    @field_validator("question")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("question cannot be empty")
        return v


class AskRequest(_Question):
    user_id: Optional[str] = None            # PRD §38: employee id, used when an internal app calls with an API key
    department: Optional[str] = None         # PRD §38 (e.g. "sales")
    mode: Literal["general", "sales_coach"] = "general"      # PRD §11.4 (Search Only = /v1/search, Department Brain = `department`)
    conversation_id: Optional[UUID] = None   # continue a saved chat; omit to start a new one (signed-in users only)
    web_search: bool = False                 # owner 2026-10-24: the user switched Web Search on for this question
    images: list[str] = Field(default_factory=list, max_length=4)   # owner 2026-10-24: pasted images as data URLs
    client_id: Optional[UUID] = None         # owner 2026-12-22: the client this is about (docs/PRD_GAPS.md "Client questions")
    # QA 2026-10-25: follow-ups keep the picture. The browser resends the chat's last image(s) (nothing is stored on the server)
    # and marks them as shared earlier, so "what about the second line?" or "make it blue" still sees the image.
    images_earlier: bool = False

    @field_validator("images")
    @classmethod
    def _images_ok(cls, v: list[str]) -> list[str]:
        return [check_data_url(u) for u in v]


class SearchRequest(_Question):
    debug: bool = False                      # administrators only: also return the raw scores (used to calibrate confidence)
    user_id: Optional[str] = None
    department: Optional[str] = None
    conversation_id: Optional[UUID] = None


def _remember(svc, caller, conversation_id, question, mode, department_id, assistant_content):
    """Save the exchange to the user's chat history. Not done for API-key calls (apps keep their own conversations)."""
    store = getattr(svc, "conversations", None)
    if caller.key is not None or store is None:
        return None
    uid = caller.principal.user_id
    if conversation_id is None:
        title = " ".join(question.split())
        conversation_id = store.create(uid, (title[:60] + "…") if len(title) > 60 else title, mode, department_id)
    elif not store.owns(uid, conversation_id):
        raise HTTPException(404, "chat not found")
    store.add_exchange(conversation_id, {"text": question}, assistant_content)
    return conversation_id


CHAT_MEMORY_DAYS = 7              # owner 2026-12-22: "each chat have its own memory for 7 days so that it can understand everything"
CHAT_MEMORY_WORDS = 8000          # implementation necessity: bounds cost and speed; questions + answers kept in full (docs/PRD_GAPS.md)
USER_MEMORY_WORDS = 4000          # beyond that only the user's own words (the facts about the client) are kept
OLD_CHAT_WORDS = 1000             # owner 2026-10-21: "remember ~1000 words within each chat"; still true after 7 days


def _age_days(at) -> int:
    return max(0, (datetime.now(timezone.utc) - at).days) if at is not None else 0


def _history(svc, caller, conversation_id) -> list[tuple]:
    """(question, answer, rating, age in days) of THIS user's chat, oldest first, so the assistant understands the whole situation:
    everything from the last CHAT_MEMORY_DAYS within the size limits above. The newest pair is always kept."""
    store = getattr(svc, "conversations", None)
    if conversation_id is None or caller.key is not None or store is None:
        return []
    conv = store.get(caller.principal.user_id, conversation_id)
    pairs, pending = [], None
    for m in (conv or {}).get("messages", []):
        c = m["content"]
        if m["role"] == "user":
            pending, at = c.get("text"), m.get("created_at")
        elif pending:
            answered = c.get("kind") == "ask" and c.get("answer") and c.get("answer") != NOT_FOUND_TEXT   # not the fixed refusal
            pairs.append([pending, c["answer"] if answered else "", c.get("query_id") if answered else None, _age_days(at)])
            pending = None
    kept, used, short = [], 0, False
    for p in reversed(pairs):
        asked, n = len(p[0].split()), len(p[0].split()) + len((p[1] or "").split())
        recent = p[3] < CHAT_MEMORY_DAYS
        if not kept or (not short and used + n <= (CHAT_MEMORY_WORDS if recent else OLD_CHAT_WORDS)):
            kept.append(p)
            used += n
        elif recent and used + asked <= CHAT_MEMORY_WORDS + USER_MEMORY_WORDS:
            short = True
            kept.append([p[0], "", None, p[3]])
            used += asked
        else:
            break
    pairs = kept[::-1]
    ratings = {}
    if getattr(svc.settings, "feedback_learning", False) and hasattr(svc.ops, "helpful_by_query"):
        try:                                                          # a rejected answer is marked so the model does not repeat it
            ratings = svc.ops.helpful_by_query(caller.principal.user_id, [UUID(p[2]) for p in pairs if p[2]])
        except Exception:
            ratings = {}
    mark = lambda qid: None if not qid else ("helpful" if ratings.get(UUID(qid)) is True else "not helpful" if ratings.get(UUID(qid)) is False else None)
    return [(q, a, mark(qid), days) for q, a, qid, days in pairs]


def _asker(svc, caller):
    """Who is asking and their own answer preferences, for tailoring the answer. Signed-in users only: an app calling with an
    API key is not a person with a role or preferences."""
    if caller.key is not None:
        return None, None
    p = caller.principal
    user = svc.users.get(p.user_id) or {}
    names = {d["id"]: d["name"] for d in svc.users.list_departments()}
    prefs = clean_preferences(user.get("preferences"))
    hints = learned_hints(svc, p.user_id, user) if prefs.get("learn") else []
    if hints:
        prefs["learned_style"] = hints
    return {"role": p.role.value, "departments": sorted(names[d] for d in p.department_ids if d in names)}, prefs


def _client(svc, caller, client_id, scope, question):
    """The chosen client's facts for the model and the guide for the employee. Same department rule as /v1/clients."""
    if client_id is None:
        return None, None
    departments = client_scope(caller.principal) if caller.key is None else set(scope)
    store = client_store(svc)
    try:
        client, facts = store.get_client(client_id, departments), store.current(client_id, departments)
    except PermissionDenied:
        raise HTTPException(404, "client not found") from None
    guide = build_guide(facts, hold=looks_upset(question))
    # The client's name and id are not sent to the model: it only needs what they told us.
    return ({"facts": prompt_facts(facts), "tips": guide["tips"]},
            {"client": {"id": str(client["id"]), "name": client["display_name"]}, **guide})


def _check_chat(svc, caller, conversation_id) -> None:
    """Refuse a foreign chat id before doing any work."""
    store = getattr(svc, "conversations", None)
    if conversation_id is not None and caller.key is None and store is not None and not store.owns(caller.principal.user_id, conversation_id):
        raise HTTPException(404, "chat not found")


def _scope(svc: Services, caller: Caller, department: Optional[str]):
    p = caller.principal
    requested = None
    if department:
        d = svc.users.department_by_name(department)
        if not d:
            raise HTTPException(400, f"unknown department {department!r}")
        requested = d["id"]
    try:
        scope = resolve_department_scope(p, svc.users.all_department_ids(), requested, caller.key_department_ids)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    return scope, requested


def _sales_departments(svc, scope: frozenset, requested: Optional[UUID]) -> frozenset:
    """Whose past chats are the examples (settings.sales_history_department); a picked department wins and access is never widened."""
    name = getattr(svc.settings, "sales_history_department", None)
    d = svc.users.department_by_name(name) if name and requested is None else None
    return frozenset({d["id"]}) if d and d["id"] in scope else scope


def _log(svc, caller, requested, mode, res, answer, started, gap_id=None):
    extra = {"gap_id": gap_id} if gap_id else {}
    return svc.ops.log_query(**extra,
        user_id=caller.principal.user_id, api_key_id=caller.key["id"] if caller.key else None, department_id=requested,
        mode=mode, original=res.query.original, normalized=res.query.normalized, language=res.query.language,
        confidence=res.confidence, score=res.confidence_score, found=bool(res.retrieved) and res.confidence != "low",
        retrieved=[{"chunk_id": str(c.chunk_id), "title": c.title, "section": c.section, "version": c.version}
                   for c in res.retrieved],
        answer=answer, latency_ms=int((time.monotonic() - started) * 1000))


@router.post("/ask")
def ask(body: AskRequest, caller: Caller = Depends(api_caller("ask")), svc: Services = Depends(get_services)):
    caller = resolve_caller(caller, body.user_id, svc)
    if not can(caller.principal.role, P.ASK):
        raise HTTPException(403, "your role cannot ask questions")
    if caller.key is None:
        ai_budget(svc, caller.principal.user_id)          # F1: per-user limit on paid model calls
    paused = answers_paused(svc)                      # §7 System incident control
    if paused:
        raise HTTPException(503, paused)
    scope, requested = _scope(svc, caller, body.department)
    _check_chat(svc, caller, body.conversation_id)
    started = time.monotonic()
    client_facts, guide = _client(svc, caller, body.client_id, scope, body.question)
    asker, prefs = _asker(svc, caller)
    if client_facts:
        asker = {**(asker or {}), "client": client_facts}
    levels = svc.settings.levels_for(caller.principal.role.value)
    store = getattr(svc.search, "store", None)
    # PRD §8: re-check publication and permissions of every cited version right before the answer is returned
    recheck = (lambda ids: store.still_eligible(list(ids), scope, levels)) if hasattr(store, "still_eligible") else None
    try:
        res = svc.ask.ask(body.question, scope, include_sales_history=body.mode == "sales_coach",
                          sales_department_ids=_sales_departments(svc, scope, requested), levels=levels,
                          history=_history(svc, caller, body.conversation_id), asker=asker, preferences=prefs, recheck=recheck,
                          web_search=body.web_search, images=body.images, images_earlier=body.images_earlier)
    except RuntimeError as e:                    # e.g. no answer-model API key configured yet
        raise HTTPException(503, str(e))
    gap_id = None
    if not res.found and caller.key is None:     # §9 gap loop: an unanswered employee question becomes a de-duplicated gap
        gap_id = record_gap(svc, caller.principal, body.question, requested)
    query_id = _log(svc, caller, requested, body.mode, res, res.answer, started, gap_id)
    out = {"query_id": str(query_id), "answer": res.answer, "confidence": res.confidence}   # PRD §38 shape
    if res.task:
        out["task"] = res.task                                             # V2 2026-10-26: which task the message was routed to
    if can(caller.principal.role, P.VIEW_SOURCES):
        out["sources"] = res.sources
    if res.historical_cases is not None:
        out["historical_cases"] = res.historical_cases
    if res.web_sources:
        out["web_sources"] = res.web_sources                               # owner 2026-10-24 Web Search links
    if res.actions:
        out["actions"] = res.actions                                       # §6 FR-CHAT-04: offer Report missing information
    if gap_id:
        out["gap_id"] = str(gap_id)
    stored_q = body.question + (f"\n[{len(body.images)} image(s) attached]" if body.images else "")   # images are not stored
    cid = _remember(svc, caller, body.conversation_id, stored_q, body.mode, requested,
                    {"kind": "ask", "mode": body.mode, "question": body.question, **out,
                     **({"client_id": str(body.client_id)} if body.client_id else {})})   # only the id: facts can be deleted, chats keep no copy
    if cid is not None:
        out["conversation_id"] = str(cid)
    if guide is None and res.task == "client_reply" and getattr(svc, "clients", None) is not None:
        guide = {"client": None, **build_guide([], hold=looks_upset(body.question))}      # no client chosen yet
    if guide is not None:
        out["client_guide"] = guide
    return out


@router.post("/search")
def search(body: SearchRequest, caller: Caller = Depends(api_caller("search")), svc: Services = Depends(get_services)):
    """Raw retrieval, no LLM generation (PRD §39)."""
    caller = resolve_caller(caller, body.user_id, svc)
    if not can(caller.principal.role, P.ASK):
        raise HTTPException(403, "your role cannot search")
    scope, requested = _scope(svc, caller, body.department)
    _check_chat(svc, caller, body.conversation_id)
    started = time.monotonic()
    history = _history(svc, caller, body.conversation_id)
    out = svc.search.search(body.question, scope, svc.settings.levels_for(caller.principal.role.value),
                            previous_question=history[-1][0] if history else None)

    class _R:                                              # reuse the logging helper
        query, retrieved, confidence, confidence_score = out.query, out.candidates, out.confidence, out.confidence_score
    _log(svc, caller, requested, "search_only", _R, None, started)
    debug = body.debug and can(caller.principal.role, P.MANAGE_SYSTEM)
    result = {"results": [{"text": c.text, "score": c.best_score, "source": c.title,
                           **({"section": c.section, "vector_score": c.vector_score, "rerank_score": c.rerank_score} if debug else {})}
                          for c in out.candidates]}
    if debug:
        result["confidence"] = out.confidence
        result["timings"] = out.timings
    cid = _remember(svc, caller, body.conversation_id, body.question, "search", requested,
                    {"kind": "search", "question": body.question, **result})
    if cid is not None:
        result["conversation_id"] = str(cid)
    return result
