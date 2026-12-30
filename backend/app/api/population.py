"""Agents, their personas and their stories."""

import random
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import config
from app.services import analysis, population, talk
from app.services.personas import personas, write
from app.simulation import db

router = APIRouter()


def _agent(agent_id: str) -> dict[str, Any]:
    agent = db.get_agent(agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found.")
    return agent


@router.get("/api/agents")
def list_agents() -> dict[str, Any]:
    agents = db.list_agent_rows()
    return {"count": len(agents), "agents": agents}


@router.get("/api/agents/{agent_id}")
def get_agent(agent_id: str) -> dict[str, Any]:
    return {**_agent(agent_id), "persona": db.get_persona_sections(agent_id)}


class Ids(BaseModel):
    # Null removes everyone.
    ids: list[str] | None = Field(default=None, max_length=config.MAX_POPULATION)


@router.post("/api/agents/delete")
def delete_agents(request: Ids) -> dict[str, int]:
    """Remove agents from the population. Runs they took part in are kept."""
    if request.ids is None:
        personas.cancel()
    return {"deleted": db.delete_agents(request.ids)}


# ─── Adding people ───────────────────────────────────────────────────────────


class Sample(BaseModel):
    count: int = Field(ge=1)
    countries: list[str] = Field(default_factory=list, max_length=250)
    roles: list[str] = Field(default_factory=list, max_length=100)
    min_age: int = 18
    max_age: int = 85
    seed: int | None = None
    write_personas: bool = True


@router.post("/api/population", status_code=201)
def add_sample(request: Sample) -> dict[str, Any]:
    seed = random.randrange(2**31) if request.seed is None else request.seed
    options = request.model_dump(exclude={"write_personas", "seed"})
    try:
        agents = population.add(population.draft(**options, seed=seed))
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if request.write_personas:
        personas.enqueue(agents)
    return {"added": len(agents), "seed": seed, "agents": agents}


class Description(BaseModel):
    text: str = Field(min_length=3, max_length=600)


@router.post("/api/population/describe")
def describe(request: Description) -> dict[str, Any]:
    """Turn a sentence into sampling settings. Creates nothing."""
    return population.from_description(request.text)


class Panel(BaseModel):
    csv: str = Field(min_length=1, max_length=20_000_000)
    write_personas: bool = False


@router.post("/api/population/import", status_code=201)
def import_panel(request: Panel) -> dict[str, Any]:
    try:
        agents, problems = population.parse_csv(request.csv)
        if not agents:
            raise ValueError(problems[0] if problems else "This file has no rows.")
        population.add(agents)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    plain = [a for a in agents if not a.get("about")]
    if request.write_personas and plain:
        personas.enqueue(plain)
    return {
        "added": len(agents),
        "skipped": len(problems),
        "problems": problems[:20],
        "agents": agents,
    }


# ─── Personas ────────────────────────────────────────────────────────────────


@router.get("/api/personas/status")
def persona_status() -> dict[str, Any]:
    return personas.stats()


@router.post("/api/personas/cancel")
def cancel_personas() -> dict[str, int]:
    return {"cancelled": personas.cancel()}


@router.post("/api/personas/write", status_code=202)
def write_missing() -> dict[str, int]:
    """Queue everyone who has no written persona, including failed attempts."""
    waiting = [
        a
        for a in db.list_agent_rows()
        if a["persona_status"] in ("none", "failed", None)
    ]
    return {"queued": personas.enqueue(waiting) if waiting else 0}


@router.post("/api/agents/{agent_id}/persona")
def write_persona(agent_id: str) -> dict[str, str]:
    return write(_agent(agent_id))


# ─── One agent ───────────────────────────────────────────────────────────────


@router.get("/api/agents/{agent_id}/history")
def history(agent_id: str) -> dict[str, Any]:
    """Every answer an agent has given, in every run."""
    return {"agent_id": agent_id, "history": db.get_agent_history(agent_id)}


@router.get("/api/runs/{run_id}/agents/{agent_id}")
def participant(run_id: str, agent_id: str) -> dict[str, Any]:
    """An agent as recorded in one run: who they are, what reached them, what they did."""
    society = db.load_checkpoint(run_id, 0)
    agent = (society or {}).get("agents", {}).get(agent_id)
    return {**analysis.story(run_id, agent_id), "agent": agent}


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    run_id: str | None = None
    cycle: int | None = Field(default=None, ge=0)


@router.post("/api/agents/{agent_id}/interview")
def interview(agent_id: str, request: Question) -> dict[str, Any]:
    if not request.run_id:
        _agent(agent_id)
    return talk.interview(
        agent_id, request.question.strip(), request.run_id, request.cycle
    )


@router.get("/api/agents/{agent_id}/interviews")
def interviews(agent_id: str, run_id: str | None = None) -> dict[str, Any]:
    return {"interviews": db.get_interviews(agent_id, run_id)}
