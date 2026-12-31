"""Written personas: one model call per agent, in a queue that can be stopped."""

from __future__ import annotations

import json
import logging
import queue
import re
import threading
import time
from collections import deque
from typing import Any

from app import config
from app.services.llm import LLMError, LLMUnavailable, get_llm
from app.simulation import db
from app.simulation.executor import clean, seed_for, system_prompt

logger = logging.getLogger(__name__)

SECTIONS = {
    "Background": "where they come from and one event that shaped them",
    "Household": "who they live with, who depends on them, who they turn to",
    "Work and money": "what a normal working day looks like and how secure their income is",
    "Values": "what they care about most and one thing they would never do",
    "Worries": "what keeps them awake",
    "Voice": "how they talk, ending with one sentence in their own words",
}


def as_text(sections: dict[str, str]) -> str:
    """A persona as plain text for prompts."""
    parts = []
    for name, text in sections.items():
        # Personas from older releases are long markdown files with headings.
        body = re.sub(r"^\s*#.*$", "", text, flags=re.MULTILINE)
        if "(Generation " not in body and body.strip():
            parts.append(f"{name}: {clean(body)[:500]}")
    return "\n".join(parts)


def persona_text(agent_id: str) -> str:
    return as_text(db.get_persona_sections(agent_id))


def compose(agent: dict[str, Any]) -> dict[str, str]:
    """Have the model write one persona."""
    fields = {name: {"type": "string"} for name in SECTIONS}
    guide = "\n".join(
        f"{name}: {what}, two sentences" for name, what in SECTIONS.items()
    )
    facts = system_prompt({**agent, "persona": ""}).rsplit("\nThink,", 1)[0]
    reply = get_llm().generate_json(
        "You write short, believable profiles of ordinary people. Be specific: use names, "
        "places, amounts and dates. Avoid clichés about countries and jobs. Write in the "
        f"second person (“You ...”), as JSON with these fields:\n{guide}",
        f"{facts}\n\nWrite this person's profile, as JSON.",
        fields,
        temperature=0.9,
        seed=seed_for("persona", agent["id"]),
    )
    sections = {name: clean(text) for name, text in reply.items() if clean(text)}
    if len(sections) < len(SECTIONS) // 2:
        raise LLMError("The model left most of the persona empty.")
    return sections


def write(agent: dict[str, Any]) -> dict[str, str]:
    """Write and store the persona of someone in the population."""
    sections = compose(agent)
    db.save_persona(agent["id"], sections)
    return sections


class PersonaQueue:
    """Writes personas in the background and reports progress."""

    def __init__(self) -> None:
        self._jobs: queue.Queue[dict[str, Any]] = queue.Queue()
        self._lock = threading.Lock()
        self._scheduled: set[str] = set()
        self._reset()

    def _reset(self) -> None:
        self.total = self.completed = self.failed = 0
        self.active: dict[str, str] = {}
        self.done: deque[str] = deque(maxlen=5)
        self.problems: deque[dict[str, str]] = deque(maxlen=3)
        self.started = time.monotonic()
        self.ended: float | None = None
        self.workers = 0

    @property
    def pending(self) -> int:
        return self._jobs.qsize()

    def enqueue(self, agents: list[dict[str, Any]]) -> int:
        with self._lock:
            agents = [a for a in agents if a["id"] not in self._scheduled]
            if not agents:
                return 0
            if not self.workers:
                self._reset()
            db.set_persona_status([a["id"] for a in agents], "queued")
            for agent in agents:
                self._jobs.put(agent)
                self._scheduled.add(agent["id"])
            self.total += len(agents)
            self.ended = None
            wanted = min(get_llm().config.concurrency, self.pending)
            for _ in range(max(0, wanted - self.workers)):
                self.workers += 1
                threading.Thread(target=self._work, daemon=True).start()
        return len(agents)

    def _drop_waiting(self) -> list[dict[str, Any]]:
        """Empty the queue. Needs the lock."""
        dropped = []
        while not self._jobs.empty():
            dropped.append(self._jobs.get_nowait())
        self._scheduled.difference_update(a["id"] for a in dropped)
        return dropped

    def cancel(self) -> int:
        """Drop everyone still waiting. Personas being written right now still finish."""
        with self._lock:
            dropped = self._drop_waiting()
            db.set_persona_status([a["id"] for a in dropped], "none")
            self.total -= len(dropped)
        return len(dropped)

    def _fail_waiting(self, problem: str) -> None:
        with self._lock:
            dropped = self._drop_waiting()
            db.set_persona_status([a["id"] for a in dropped], "failed")
            self.failed += len(dropped)
            self.problems.extendleft(
                {"name": a["name"], "error": problem} for a in dropped
            )

    def _work(self) -> None:
        while True:
            with self._lock:
                try:
                    agent = self._jobs.get_nowait()
                except queue.Empty:
                    self.workers -= 1
                    if not self.workers:
                        self.ended = time.monotonic()
                    return
                self.active[agent["id"]] = agent["name"]
            problem, gone = None, not db.get_agent(agent["id"])
            try:
                if not gone:
                    write(agent)
            except LLMUnavailable as error:
                # The next agent would fail the same way, so stop here.
                problem = str(error)
                self._fail_waiting(problem)
            except LLMError as error:
                problem = str(error)
            except Exception:
                logger.exception("Persona failed for %s", agent["id"])
                problem = "Unexpected error. See the server log."
            if problem:
                db.set_persona_status([agent["id"]], "failed")
            with self._lock:
                self.active.pop(agent["id"], None)
                self._scheduled.discard(agent["id"])
                if gone:  # Removed from the population while waiting.
                    self.total -= 1
                elif problem:
                    self.failed += 1
                    self.problems.appendleft({"name": agent["name"], "error": problem})
                else:
                    self.completed += 1
                    self.done.appendleft(agent["name"])

    def stats(self) -> dict[str, Any]:
        with self._lock:
            finished = self.completed + self.failed
            elapsed = (self.ended or time.monotonic()) - self.started
            left = self.total - finished
            return {
                "total": self.total,
                "completed": self.completed,
                "failed": self.failed,
                "pending": self.pending,
                "in_progress": len(self.active),
                "completion_percent": 100 * finished / self.total if self.total else 0,
                "avg_time_per_agent": round(elapsed / finished, 2)
                if finished
                else None,
                "estimated_time_remaining": round(elapsed / finished * left, 1)
                if finished
                else None,
                "elapsed_seconds": round(elapsed, 1),
                "current_agents": list(self.active.values()),
                "recently_completed": list(self.done),
                "recently_failed": list(self.problems),
                "workers": self.workers,
            }


personas = PersonaQueue()


def recover_from_disk() -> int:
    """Bring agents stored as folders by older releases into the database."""
    folder = config.AGENTS_DATA_DIR
    if not folder.is_dir():
        return 0
    known = {a["id"] for a in db.list_agent_rows()}
    found = 0
    for home in sorted(folder.iterdir()):
        meta = home / "metadata.json"
        if home.name in known or not meta.is_file():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except ValueError:
            logger.warning("Skipped unreadable agent metadata: %s", meta)
            continue
        if not data.get("name"):
            continue
        db.save_agents(
            [
                {
                    **data,
                    "id": home.name,
                    "age": data.get("age") or 30,
                    "role": data.get("role") or "Not stated",
                    "role_label": data.get("role_label") or data.get("roleLabel"),
                    "region": data.get("region") or "Not stated",
                    "traits": {},
                }
            ]
        )
        sections = {
            f.stem: f.read_text(encoding="utf-8") for f in sorted(home.glob("*.md"))
        }
        if sections and not any("(Generation " in t for t in sections.values()):
            db.save_persona(home.name, sections)
        found += 1
    return found
