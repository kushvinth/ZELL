"""Runs, branches, comparisons and exports."""

import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.services import analysis, bundle, report, talk
from app.services.search import reload_index_from_db
from app.simulation import db, study
from app.simulation.orchestrator import create_run, fork, orchestrator, repeat

router = APIRouter()


class Audience(BaseModel):
    countries: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    share: float = Field(default=1.0, gt=0, le=1)


class Event(BaseModel):
    cycle: int = Field(ge=1)
    event: str = Field(min_length=1, max_length=2000)
    audience: Audience | None = None


class Conditions(BaseModel):
    temperature: int | None = Field(default=None, ge=-60, le=60)
    wind: int | None = Field(default=None, ge=0, le=300)
    rain: int | None = Field(default=None, ge=0, le=100)
    conflict: int | None = Field(default=None, ge=0, le=100)
    step: str | None = None
    news: str | None = None
    contacts: bool | None = None


def _run(run_id: str) -> dict[str, Any]:
    run = db.get_simulation_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found.")
    return run


def _events(items: list[Event]) -> list[dict[str, Any]]:
    return [e.model_dump(exclude_none=True) for e in items]


# ─── Starting and controlling ────────────────────────────────────────────────


class Start(BaseModel):
    event: str = Field(default="", max_length=2000)
    cycles: int = Field(default=4, ge=1)
    year: int = Field(ge=1, le=9999)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    sample: int | None = Field(default=None, ge=1)
    label: str | None = Field(default=None, max_length=120)
    schedule: list[Event] = Field(default_factory=list, max_length=100)
    conditions: Conditions = Field(default_factory=Conditions)


@router.post("/api/runs", status_code=202)
def start(request: Start) -> dict[str, str]:
    run_id = create_run(
        request.event,
        request.cycles,
        request.year,
        schedule=_events(request.schedule),
        conditions=request.conditions.model_dump(exclude_none=True),
        seed=request.seed,
        sample=request.sample,
        label=request.label,
    )
    orchestrator.submit([run_id])
    return {"run_id": run_id}


@router.get("/api/runs")
def list_runs() -> dict[str, Any]:
    """Every run with the figures its timeline shows."""
    points, last = db.cycle_points(), db.last_cycles()
    runs = db.list_simulation_runs()
    known = {r["run_id"]: r for r in runs}

    def history(run: dict[str, Any]) -> list[dict[str, Any]]:
        """A branch shares the figures of its parent up to the cycle it left at."""
        own = points.get(run["run_id"], [])
        parent = known.get(run["parent_run_id"])
        if not parent:
            return own
        return [p for p in history(parent) if p["cycle"] <= run["fork_cycle"]] + own

    return {
        "runs": [
            {
                **run,
                # Runs from before checkpoints can be read but not branched.
                "last_cycle": last.get(run["run_id"]) or run["fork_cycle"] or 0,
                "can_branch": run["run_id"] in last or bool(run["parent_run_id"]),
                "points": history(run),
            }
            for run in runs
        ]
    }


@router.get("/api/runs/status")
def status() -> dict[str, Any]:
    return orchestrator.status()


@router.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return {
        **_run(run_id),
        "checkpoints": db.checkpoint_cycles(run_id),
        "cycles_recorded": db.get_run_evolution(run_id),
        "bulletins": db.get_bulletins(run_id),
    }


class Edit(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=20_000)
    pinned: bool | None = None


@router.patch("/api/runs/{run_id}")
def edit_run(run_id: str, request: Edit) -> dict[str, Any]:
    _run(run_id)
    if changes := request.model_dump(exclude_unset=True):
        db.update_run(
            run_id,
            **{
                k: v.strip() or None if isinstance(v, str) else v
                for k, v in changes.items()
            },
        )
    return _run(run_id)


@router.delete("/api/runs/{run_id}")
def delete_run(run_id: str) -> dict[str, Any]:
    """Delete a run and everything branched from it."""
    _run(run_id)
    ids = [run_id, *db.descendants(run_id)]
    if any(orchestrator.is_active(i) for i in ids):
        raise HTTPException(409, "Stop this run and its branches before deleting them.")
    for poll in db.list_polls():
        if poll["run_id"] in ids:
            talk.pollster.stop(poll["id"])
    db.delete_runs(ids)
    reload_index_from_db()
    return {"deleted": ids}


@router.post("/api/runs/{run_id}/stop", status_code=202)
def stop(run_id: str) -> dict[str, str]:
    _run(run_id)
    if not orchestrator.stop(run_id):
        raise HTTPException(409, "This run is no longer active.")
    return {"run_id": run_id}


class Resume(BaseModel):
    cycles: int | None = Field(default=None, ge=1)


@router.post("/api/runs/{run_id}/resume", status_code=202)
def resume(run_id: str, request: Resume) -> dict[str, str]:
    """Continue from the last finished cycle, optionally for longer than planned."""
    _run(run_id)
    orchestrator.resume(run_id, request.cycles)
    return {"run_id": run_id}


class Branch(BaseModel):
    cycle: int = Field(ge=0)
    until: int | None = Field(default=None, ge=1)
    # Everything after the branch point. Null keeps the parent's plan.
    schedule: list[Event] | None = Field(default=None, max_length=100)
    conditions: Conditions | None = None
    model: str | None = Field(default=None, max_length=200)
    label: str | None = Field(default=None, max_length=120)
    repeats: int = Field(default=1, ge=0, le=3)
    reruns: int = Field(default=1, ge=0, le=3)


@router.post("/api/runs/{run_id}/fork", status_code=202)
def branch(run_id: str, request: Branch) -> dict[str, list[str]]:
    _run(run_id)
    ids = fork(
        run_id,
        request.cycle,
        until=request.until,
        schedule=None if request.schedule is None else _events(request.schedule),
        conditions=request.conditions.model_dump(exclude_unset=True)
        if request.conditions
        else None,
        model=request.model,
        label=request.label,
        repeats=request.repeats,
        reruns=request.reruns,
    )
    orchestrator.submit(ids)
    return {"run_ids": ids}


class Repeat(BaseModel):
    people: int = Field(ge=study.MIN_AGENTS)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


@router.post("/api/runs/{run_id}/repeat", status_code=202)
def repeat_study(run_id: str, request: Repeat) -> dict[str, list[str]]:
    """Run a study, or one branch of it, again with other people like the first."""
    _run(run_id)
    ids = repeat(run_id, request.people, request.seed)
    orchestrator.submit(ids)
    return {"run_ids": ids}


@router.get("/api/runs/{run_id}/repeats")
def get_repeats(run_id: str, window: Literal["last", "all"] = "last") -> dict[str, Any]:
    """What a branch did in every repeat of its study, and over everyone at once."""
    return study.repeats(_run(run_id), window)


class Prompt(BaseModel):
    run_id: str | None = None
    cycle: int | None = Field(default=None, ge=0)
    year: int = Field(default=2026, ge=1, le=9999)


@router.post("/api/suggest")
def suggest(request: Prompt) -> dict[str, list[str]]:
    return {"ideas": talk.suggest(request.run_id, request.cycle, request.year)}


# ─── Reading ─────────────────────────────────────────────────────────────────


@router.get("/api/runs/{run_id}/compare")
def compare(run_id: str, window: Literal["last", "all"] = "last") -> dict[str, Any]:
    run = _run(run_id)
    if not run["parent_run_id"]:
        raise HTTPException(
            400, "Choose a branch to compare it with its unchanged run."
        )
    return study.compare(run, window)


@router.get("/api/runs/{run_id}/options")
def options(
    run_id: str,
    window: Literal["last", "all"] = "last",
    against: str | None = Query(None, max_length=64),
) -> dict[str, Any]:
    """Every change tried on a run, against the unchanged run or one of the others."""
    return study.options(_run(run_id), window, against)


@router.get("/api/runs/{run_id}/worlds/{agent_id}")
def worlds(run_id: str, agent_id: str) -> dict[str, Any]:
    run = _run(run_id)
    if not run["parent_run_id"]:
        raise HTTPException(400, "Choose a branch to see an agent in both timelines.")
    return study.worlds(run, agent_id)


@router.get("/api/runs/{run_id}/frames")
def frames(run_id: str) -> dict[str, Any]:
    run = _run(run_id)
    return {**analysis.frames(run_id), "twin": study.twin(run)}


@router.get("/api/runs/{run_id}/spread")
def spread(run_id: str) -> dict[str, Any]:
    _run(run_id)
    return analysis.spread(run_id)


@router.get("/api/runs/{run_id}/health")
def health(run_id: str) -> dict[str, Any]:
    _run(run_id)
    return analysis.health(run_id)


@router.get("/api/runs/{run_id}/network")
def network(run_id: str) -> dict[str, Any]:
    """Who knows whom, who told whom and where trust moved. Recorded links only."""
    _run(run_id)
    society = db.load_checkpoint(run_id, 0) or {}
    ties = society.get("ties", {})
    return {
        "agents": db.get_run_agent_nodes(run_id),
        "ties": [[a, b] for a, known in ties.items() for b in known if a < b],
        "talk": [
            {
                "from": e["source_agent_id"],
                "to": e["agent_id"],
                "cycle": e["cycle"],
                "event": e["event"],
                "words": e["content"],
            }
            for e in db.get_exposures(run_id)
            if e["kind"] == "contact"
        ],
        "trust": [
            {
                "from": r["source_agent_id"],
                "to": r["target_agent_id"],
                "cycle": r["cycle"],
                "kind": r["relation_type"],
                "words": r["context"],
            }
            for r in db.get_run_relationships(run_id)
        ],
    }


# ─── Exports and study files ─────────────────────────────────────────────────

EXPORTS = {
    "pdf": ("application/pdf", lambda i: report.to_pdf(report.build(i))),
    "html": ("text/html; charset=utf-8", lambda i: report.to_html(report.build(i))),
    "md": (
        "text/markdown; charset=utf-8",
        lambda i: report.to_markdown(report.build(i)),
    ),
    "tex": (
        "application/x-tex; charset=utf-8",
        lambda i: report.to_latex(report.build(i)),
    ),
    "csv": ("text/csv; charset=utf-8", report.to_csv),
    "jsonl": ("application/x-ndjson; charset=utf-8", report.to_jsonl),
    "zell": ("application/gzip", bundle.pack),
}


@router.get("/api/runs/{run_id}/export")
def export(
    run_id: str, format: str = Query(pattern=f"^({'|'.join(EXPORTS)})$")
) -> Response:
    run = _run(run_id)
    media, render = EXPORTS[format]
    slug = re.sub(r"[^a-z0-9]+", "-", (run["label"] or run["event_name"]).lower())
    name = f"zell-{slug.strip('-')[:48].strip('-') or 'run'}-{run_id[:8]}.{format}"
    return Response(
        render(run_id),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/api/studies", status_code=201)
async def open_study(request: Request) -> dict[str, Any]:
    """Add a .zell file. The body is the file itself."""
    # Browsers only send this type across sites after asking, so a stray page can't post here.
    if request.headers.get("content-type") != "application/gzip":
        raise HTTPException(415, "Send the study as application/gzip.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > bundle.MAX_BYTES // 4:
            raise HTTPException(413, "This file is too large.")
    return bundle.unpack(bytes(body))


@router.post("/api/studies/sample", status_code=201)
def open_sample() -> dict[str, Any]:
    if not bundle.SAMPLE.is_file():
        raise HTTPException(404, "This build has no sample study.")
    return bundle.unpack(bundle.SAMPLE.read_bytes())
