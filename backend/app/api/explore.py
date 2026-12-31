"""Searching answers, asking the workbench and running polls."""

import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.services import notebook, report, talk
from app.services.llm import get_llm
from app.services.search import search_responses
from app.simulation import db

router = APIRouter()


@router.get("/api/runs/{run_id}/responses")
def responses(
    run_id: str,
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    cycle: int | None = None,
    agent_id: str | None = None,
    leaving: bool = False,
    lost_trust: bool = False,
    q: str = Query("", max_length=300),
) -> dict[str, Any]:
    """A page of answers. A search ranks by relevance and respects every filter."""
    if not db.get_simulation_run(run_id):
        raise HTTPException(404, "Run not found.")
    if not q.strip():
        return db.get_run_responses(
            run_id,
            page=page,
            per_page=per_page,
            cycle=cycle,
            agent_id=agent_id,
            migrating_only=leaving,
            less_trusting_only=lost_trust,
        )
    rows = {
        r["id"]: r
        for r in db.get_answers(run_id, agent_id=agent_id)
        if (cycle is None or r["cycle"] == cycle)
        and (not leaving or r["is_migrating"])
        and (not lost_trust or r["is_less_trusting"])
    }
    hits, corrected = search_responses(q, set(rows))
    chosen = hits[(page - 1) * per_page : page * per_page]
    return {
        "total": len(hits),
        "page": page,
        "per_page": per_page,
        "pages": max(1, -(-len(hits) // per_page)),
        "corrected": corrected,
        "responses": [
            {
                **rows[h["meta"]["response_id"]],
                "score": h["score"],
                "snippet": h["snippet"],
            }
            for h in chosen
        ],
    }


@router.get("/api/search")
def search(q: str = Query(min_length=1, max_length=300)) -> dict[str, Any]:
    """The best matches across every run, for the command palette."""
    hits, corrected = search_responses(q, None, limit=20)
    rows = db.get_responses_by_id([h["meta"]["response_id"] for h in hits])
    names = {
        r["run_id"]: r["label"] or r["event_name"] for r in db.list_simulation_runs()
    }
    return {
        "corrected": corrected,
        "results": [
            {
                "snippet": h["snippet"],
                "run": names.get(row["run_id"]),
                **{
                    k: row[k]
                    for k in ("id", "run_id", "agent_id", "agent_name", "cycle")
                },
            }
            for h in hits
            if (row := rows.get(h["meta"]["response_id"]))
        ],
    }


# ─── Workbench ───────────────────────────────────────────────────────────────


class Ask(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    run_id: str
    agent_id: str | None = None
    top_k: int = Field(default=8, ge=1, le=30)
    # False returns the measured records without asking the model.
    interpret: bool = True


@router.post("/api/workbench/ask")
def ask(request: Ask) -> dict[str, Any]:
    def model() -> Any:
        llm = get_llm()
        ready = request.interpret and llm.health_check()["status"] == "healthy"
        return llm if ready else None

    return notebook.ask(
        request.run_id, request.query.strip(), request.agent_id, request.top_k, model
    )


@router.get("/api/workbench")
def entries(run_id: str | None = None) -> dict[str, Any]:
    """Everything asked of a study, or of all of them: findings, interviews and polls."""
    return {"entries": notebook.entries(run_id)}


FORMATS = {
    "pdf": ("application/pdf", report.to_pdf),
    "html": ("text/html; charset=utf-8", report.to_html),
    "md": ("text/markdown; charset=utf-8", report.to_markdown),
    "tex": ("application/x-tex; charset=utf-8", report.to_latex),
}


@router.get("/api/workbench/export")
def export(
    format: str = Query(pattern=f"^({'|'.join([*FORMATS, 'json'])})$"),
    run_id: str | None = None,
    key: str | None = None,
) -> Response:
    found = [e for e in notebook.entries(run_id) if key in (None, e["key"])]
    if not found:
        raise HTTPException(404, "There is nothing to export yet.")
    if format == "json":
        media, body = (
            "application/json",
            json.dumps(found, ensure_ascii=False, indent=2),
        )
    else:
        media, render = FORMATS[format]
        body = render(notebook.to_report(found))
    slug = re.sub(
        r"[^a-z0-9]+", "-", found[0]["question"].lower() if key else "notebook"
    )
    name = f"zell-{slug.strip('-')[:48].strip('-') or 'finding'}.{format}"
    return Response(
        body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.delete("/api/workbench/{key}")
def forget(key: str) -> dict[str, str]:
    notebook.delete(key)
    return {"key": key}


# ─── Polls ───────────────────────────────────────────────────────────────────


class PollAudience(BaseModel):
    countries: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    count: int | None = Field(default=None, ge=1)


class Poll(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    options: list[str] = Field(min_length=2, max_length=talk.MAX_OPTIONS)
    run_id: str | None = None
    cycle: int | None = Field(default=None, ge=0)
    audience: PollAudience = Field(default_factory=PollAudience)


@router.post("/api/polls", status_code=202)
def start_poll(request: Poll) -> dict[str, str]:
    poll_id = talk.pollster.ask(
        request.question,
        request.options,
        request.run_id,
        request.cycle,
        request.audience.model_dump(exclude_none=True, exclude_defaults=True),
    )
    return {"id": poll_id}


@router.get("/api/polls")
def polls() -> dict[str, Any]:
    return {"polls": db.list_polls()}


def _poll(poll_id: str) -> dict[str, Any]:
    poll = db.get_poll(poll_id)
    if not poll:
        raise HTTPException(404, "Poll not found.")
    return poll


@router.get("/api/polls/{poll_id}")
def poll_results(poll_id: str) -> dict[str, Any]:
    return talk.tally(_poll(poll_id))


@router.post("/api/polls/{poll_id}/stop", status_code=202)
def stop_poll(poll_id: str) -> dict[str, str]:
    _poll(poll_id)
    talk.pollster.stop(poll_id)
    return {"id": poll_id}


@router.delete("/api/polls/{poll_id}")
def delete_poll(poll_id: str) -> dict[str, str]:
    if _poll(poll_id)["status"] in ("queued", "running"):
        raise HTTPException(409, "Stop this poll before deleting it.")
    db.delete_poll(poll_id)
    return {"id": poll_id}
