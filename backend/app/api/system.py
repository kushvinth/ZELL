"""Server health, model settings and model downloads."""

import os
import time
from typing import Any

import psutil
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import config
from app.services import bundle, geo
from app.services.llm import get_llm
from app.services.population import ARCHETYPES, TRAITS, occupations
from app.simulation import db
from app.simulation.executor import EMOTIONS, MOODS, NEWS, STEPS

router = APIRouter()


@router.get("/")
def root() -> dict[str, str]:
    return {"name": "ZELL", "status": "ok"}


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/system/stats")
def stats() -> dict[str, Any]:
    process = psutil.Process(os.getpid())
    memory = psutil.virtual_memory()
    return {
        "status": "online",
        "llm": get_llm().health_check(),
        "hardware": {
            "cpu_usage": psutil.cpu_percent(interval=None),
            "ram_usage": memory.percent,
            "ram_total_gb": round(memory.total / 1024**3, 1),
        },
        "backend": {
            "memory_mb": round(process.memory_info().rss / 1024**2),
            "uptime_seconds": round(time.time() - process.create_time()),
        },
        "agents": db.count_agents(),
    }


@router.get("/api/options")
def options() -> dict[str, Any]:
    """Every choice and limit the interface offers, so none are written into it."""
    return {
        "max_cycles": config.MAX_CYCLES,
        "max_population": config.MAX_POPULATION,
        "steps": STEPS,
        "news": list(NEWS),
        "emotions": EMOTIONS,
        "moods": MOODS,
        "countries": sorted(c["name"] for c in geo.countries().values()),
        "roles": sorted({o["label"] for o in occupations()}),
        "characters": ARCHETYPES,
        "traits": TRAITS,
        "sample_study": bundle.SAMPLE.is_file(),
    }


# ─── Model ───────────────────────────────────────────────────────────────────


@router.get("/api/llm/health")
def llm_health() -> dict[str, Any]:
    return get_llm().health_check()


@router.get("/api/llm/models")
def llm_models() -> dict[str, Any]:
    llm = get_llm()
    return {
        "provider": llm.config.provider,
        "current_model": llm.config.model,
        "models": llm.list_models(),
    }


class ModelName(BaseModel):
    model: str = Field(min_length=1, max_length=200, pattern=r"^[\w./:@-]+$")


@router.post("/api/llm/pull", status_code=202)
def llm_pull(request: ModelName) -> dict[str, Any]:
    try:
        get_llm().pull(request.model)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"download": get_llm().download}


@router.post("/api/llm/test")
def llm_test() -> dict[str, Any]:
    """One short request, to see whether the model answers and how fast."""
    llm = get_llm()
    calls, tokens = llm.calls, llm.output_tokens
    started = time.monotonic()
    reply = llm.generate(
        "You are a person in a social simulation. Speak plainly.",
        "Say hello and name one thing you plan to do today, in one sentence.",
        max_tokens=60,
    )
    seconds = time.monotonic() - started
    spent = llm.output_tokens - tokens if llm.calls == calls + 1 else 0
    return {
        "reply": reply,
        "seconds": round(seconds, 1),
        "tokens_per_second": round(spent / seconds, 1) if spent else None,
        "model": llm.config.model,
    }


class Settings(BaseModel):
    model: str | None = Field(default=None, min_length=1, max_length=200)
    temperature: float | None = None
    max_tokens: int | None = None
    concurrency: int | None = None


@router.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return get_llm().settings()


@router.patch("/api/settings")
def change_settings(request: Settings) -> dict[str, Any]:
    llm = get_llm()
    try:
        if request.model:
            # Some servers list nothing. Only refuse a name the list rules out.
            names = {m["name"] for m in llm.list_models()}
            if names and not {request.model, f"{request.model}:latest"} & names:
                raise ValueError(f"“{request.model}” isn't on the model server.")
        llm.save_settings(**request.model_dump(exclude_none=True))
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return llm.settings()


@router.delete("/api/settings")
def reset_settings() -> dict[str, Any]:
    get_llm().reset_settings()
    return get_llm().settings()
