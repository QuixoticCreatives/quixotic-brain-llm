"""Routes only the Portal (Sales Hub) server calls (docs/PRD_GAPS.md "Maqsad in the seller extension"; not in the PRD).

/v1/portal/assist: one button press in the seller extension, as that seller. The Portal has already checked that this seller may see this
client, the office network and the daily limit; its server-only session is what makes `group` trustworthy. A browser is refused.
/v1/integrations/portal/sales-examples: learned examples in, out, and counted; signed like the status push."""
from __future__ import annotations

import time
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...analytics import audit
from ...permissions.access import Principal
from ...permissions.roles import P
from ...retrieval.assist import assist
from ...sales_memory.portal import GROUP_DEPARTMENTS, clean_example
from ...sales_memory.schema import SalesMemoryRecord
from ..deps import SessionInfo, ai_budget, current_session, get_services, require
from ..services import Services
from .integrations import portal_signed
from .system import answers_paused

router = APIRouter(prefix="/v1", tags=["portal"])

Group = Literal["fresh", "upsell"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatLine(_Strict):
    from_: Literal["client", "seller"] = Field(alias="from")
    text: str = Field(min_length=1, max_length=1000)


class Step(_Strict):
    current: Optional[str] = Field(default=None, max_length=300)
    next: Optional[str] = Field(default=None, max_length=300)
    status: Optional[str] = Field(default=None, max_length=300)


class Knobs(_Strict):                                  # the Portal's Settings screen owns these numbers; no defaults here
    mode: Literal["sales_only", "both"]
    top_k: int = Field(ge=0, le=20)
    min_similarity: float = Field(ge=0, le=1)
    half_life_days: float = Field(gt=0, le=36500)
    so_far_weight: float = Field(ge=0, le=1)


class AssistIn(_Strict):
    task: Literal["suggest", "client_wants", "translate", "greeting", "ideas", "ask"]
    group: Group
    language: Optional[Literal["roman_urdu"]] = None
    question: Optional[str] = Field(default=None, max_length=1000)
    text: Optional[str] = Field(default=None, max_length=2000)
    chat: Optional[list[ChatLine]] = Field(default=None, max_length=400)      # the Portal sends up to 60 today; room for a full 7 days
    step: Optional[Step] = None
    examples: Knobs

    @model_validator(mode="after")
    def _needs(self):
        need = {"translate": self.text, "ask": self.question}.get(self.task, True if self.task == "greeting" else self.chat)
        if not (need.strip() if isinstance(need, str) else need):
            raise ValueError(f"{self.task} needs its text, question or chat")
        return self


def _department(svc: Services, group: str):
    name = GROUP_DEPARTMENTS[group]
    d = svc.users.department_by_name(name)
    if not d or d.get("status", "active") != "active":
        raise HTTPException(503, f'The department "{name}" does not exist or is archived.')
    return d["id"]


def portal_server(info: SessionInfo = Depends(current_session), svc: Services = Depends(get_services)) -> SessionInfo:
    if not svc.settings.portal_assist_enabled:
        raise HTTPException(404, "not found")
    if info.session.get("kind") != "portal_server":
        raise HTTPException(403, "only the Portal server can use this")
    return info


@router.post("/portal/assist")
def portal_assist(body: AssistIn, _: SessionInfo = Depends(portal_server), p: Principal = Depends(require(P.ASK)), svc: Services = Depends(get_services)):
    ai_budget(svc, p.user_id)
    paused = answers_paused(svc)
    if paused:
        raise HTTPException(503, paused)
    dept, started = _department(svc, body.group), time.monotonic()
    levels, store = svc.settings.levels_for(p.role.value), svc.search.store
    recheck = (lambda ids: store.still_eligible(list(ids), frozenset({dept}), levels)) if hasattr(store, "still_eligible") else None
    # Owner 2026-12-22: learn only from clients who paid. "Worked so far" examples are stored but used only when switched on.
    kinds = ("sale", "so_far") if body.examples.mode == "both" and svc.settings.portal_so_far_examples else ("sale",)
    try:
        out = assist(svc.ask, button=body.task, department_id=dept, levels=levels, kinds=kinds, knobs=body.examples.model_dump(),
                     chat=[{"from": m.from_, "text": m.text} for m in body.chat or []], step=body.step.model_dump() if body.step else None,
                     question=body.question, text=body.text, language=body.language,
                     asker={"role": p.role.value, "departments": [GROUP_DEPARTMENTS[body.group]]}, recheck=recheck)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    # Counts only: never the chat, the question or the answer (users' and clients' words stay private, PRD §6 FR-CHAT-09).
    marker = f"[portal assist: {body.task}]"
    svc.ops.log_query(user_id=p.user_id, api_key_id=None, department_id=dept, mode="portal_assist", original=marker, normalized=marker,
                      language=out.language, confidence=out.confidence, score=out.score, found=out.found, retrieved=[], answer=None,
                      latency_ms=int((time.monotonic() - started) * 1000))
    audit.record(svc.ops, audit.PORTAL_ASSIST, p.user_id, p.employee_id, task=body.task, group=body.group, lines=len(body.chat or []),
                 options=len(out.options), examples=len(out.examples_used))
    return {"options": out.options, "answer": out.answer, "examples_used": out.examples_used, "label": out.label, "task": body.task}


# ---- learned examples, server to server ----
class ExampleIn(_Strict):
    source_id: str = Field(pattern=r"^pex_\d{1,18}$")
    group: Group
    win_kind: Literal["sale", "so_far"]
    moment_at: datetime
    scenario: str = Field(min_length=1, max_length=1200)
    sales_stage: Optional[str] = Field(default=None, max_length=1200)
    customer_message: Optional[str] = Field(default=None, max_length=1200)
    agent_response: str = Field(min_length=1, max_length=1200)
    reaction: Optional[str] = Field(default=None, max_length=1200)
    seller_score: Optional[float] = Field(default=None, ge=0, le=1)      # optional: the seller's result (1 = best), never who it is


class ExamplesIn(_Strict):
    examples: list[ExampleIn] = Field(min_length=1, max_length=100)


class RemoveIn(_Strict):
    source_ids: list[str] = Field(min_length=1, max_length=500)


_SAME = ("customer_message", "agent_response", "scenario", "sales_stage", "reaction", "win_kind", "moment_at", "department_id", "seller_score")


@router.post("/integrations/portal/sales-examples")
def receive_examples(body: ExamplesIn, _: bytes = Depends(portal_signed), svc: Services = Depends(get_services)):
    depts = {g: _department(svc, g) for g in {e.group for e in body.examples}}
    held = svc.ops.portal_examples([e.source_id for e in body.examples])
    new, counts = {}, {"stored": 0, "updated": 0, "unchanged": 0}
    for e in body.examples:
        if e.moment_at.tzinfo is None:
            raise HTTPException(422, "moment_at needs a time zone")
        rec = {k: clean_example(v) if v else None for k, v in e.model_dump(include={"scenario", "sales_stage", "customer_message", "agent_response",
                                                                                 "reaction"}).items()}
        rec |= dict(source_id=e.source_id, win_kind=e.win_kind, moment_at=e.moment_at, department_id=depts[e.group], channel="discord", seller_score=e.seller_score,
                    outcome="closed" if e.win_kind == "sale" else "in_progress")
        old = held.get(e.source_id)
        if old and all(old.get(k) == rec[k] for k in _SAME):
            counts["unchanged"] += 1
            continue
        counts["updated" if old else "stored"] += 1
        new[e.source_id] = rec
    texts = [SalesMemoryRecord(**{k: r[k] for k in ("customer_message", "scenario")}).embedding_text() or "-" for r in new.values()]
    for rec, emb in zip(new.values(), svc.embedder.embed_many(texts) if texts else []):
        svc.ops.upsert_portal_example(rec, emb, svc.embedder.name, rec["department_id"])
    return counts


@router.post("/integrations/portal/sales-examples/remove")
def remove_examples(body: RemoveIn, _: bytes = Depends(portal_signed), svc: Services = Depends(get_services)):
    return {"removed": svc.ops.remove_portal_examples(body.source_ids)}


@router.get("/integrations/portal/sales-examples/summary")
def example_summary(_: bytes = Depends(portal_signed), svc: Services = Depends(get_services)):
    groups = {g: {"sale": 0, "so_far": 0} for g in GROUP_DEPARTMENTS}
    by_name = {v: k for k, v in GROUP_DEPARTMENTS.items()}
    for r in svc.ops.portal_example_counts():
        if r["department"] in by_name:
            groups[by_name[r["department"]]][r["win_kind"]] = r["n"]
    return {"groups": groups, "total": sum(sum(g.values()) for g in groups.values())}
