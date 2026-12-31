"""Talking to agents: interviews, polls and suggestions.

Agents answer from a saved checkpoint, as they were at the end of that cycle.
Nothing here changes a run.
"""

from __future__ import annotations

import logging
import math
import random
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from app.services.analysis import characteristics
from app.services.llm import LLMError, LLMUnavailable, get_llm
from app.services.personas import persona_text
from app.simulation import db
from app.simulation.executor import (
    clean,
    new_mind,
    seed_for,
    situation,
    step_of,
    system_prompt,
)
from app.simulation.orchestrator import RunError, load_society, reach

logger = logging.getLogger(__name__)

MAX_OPTIONS = 6


def _society(run_id: str | None, cycle: int | None) -> tuple[dict, dict, dict, int]:
    """Agents and minds at a point in a run, or today's population with fresh minds."""
    if run_id:
        run = db.get_simulation_run(run_id)
        if not run:
            raise RunError("Run not found.")
        cycle = reach(run_id) if cycle is None else cycle
        society = load_society(run_id, cycle)
        return society["agents"], society["minds"], run, cycle
    agents = {a["id"]: a for a in db.list_agent_rows()}
    config = get_llm().config
    run = {
        "year": datetime.now().year,
        "conditions": {},
        "schedule": [],
        "seed": 0,
        "model": config.model,
        "temperature": config.temperature,
    }
    return agents, defaultdict(new_mind), run, 1


def _context(agent: dict, mind: dict, run: dict, cycle: int) -> str:
    known = [
        (when, words or run["schedule"][int(index)]["event"])
        for index, (when, words) in mind["heard"].items()
        if words or int(index) < len(run["schedule"])
    ]
    brief = {"events": [], "known": sorted(known), "news": [], "contacts": []}
    text = situation(agent, mind, run, max(cycle, 1), brief)
    if mind["emotion"]:
        text += f"\nRight now you feel {mind['emotion']}."
    return text


# ─── Interviews ──────────────────────────────────────────────────────────────


def interview(
    agent_id: str, question: str, run_id: str | None, cycle: int | None
) -> dict[str, Any]:
    """Ask one agent a question. Earlier questions at the same point are remembered."""
    agents, minds, run, cycle = _society(run_id, cycle)
    agent = agents.get(agent_id)
    if not agent:
        raise RunError("This agent didn't take part in that run.")
    if not run_id:
        agent = {**agent, "persona": persona_text(agent_id)}
    earlier = [
        i
        for i in db.get_interviews(agent_id, run_id)
        if i["cycle"] == (cycle if run_id else None)
    ][-6:]
    answer = get_llm().generate(
        system_prompt(agent)
        + "\n\n"
        + _context(agent, minds[agent_id], run, cycle)
        + "\n\nSomeone is interviewing you. Answer in the first person, in two to four short "
        "sentences, the way you would really speak. If you don't know or haven't heard about "
        "something, say so.",
        question,
        model=run["model"],
        temperature=run["temperature"],
        max_tokens=260,
        history=[(i["question"], i["answer"]) for i in earlier],
    )
    return db.save_interview(
        agent_id=agent_id,
        agent_name=agent["name"],
        run_id=run_id,
        cycle=cycle if run_id else None,
        question=question,
        answer=clean(answer),
        model=run["model"] or get_llm().config.model,
    )


# ─── Polls ───────────────────────────────────────────────────────────────────


def wilson(count: int, total: int) -> tuple[float, float]:
    """95% interval for a share. Behaves at 0%, at 100% and in small groups."""
    if not total:
        return 0.0, 1.0
    z, p = 1.959964, count / total
    middle = p + z * z / (2 * total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return max(0.0, (middle - half) / scale), min(1.0, (middle + half) / scale)


class Pollster:
    """Asks a poll's question to one agent after another, in the background."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="poll")
        self._stopped: set[str] = set()

    def ask(
        self,
        question: str,
        options: list[str],
        run_id: str | None = None,
        cycle: int | None = None,
        audience: dict[str, Any] | None = None,
    ) -> str:
        options = [clean(o) for o in options if clean(o)]
        if not question.strip():
            raise RunError("Write a question first.")
        if not 2 <= len(options) <= MAX_OPTIONS:
            raise RunError(f"Give 2 to {MAX_OPTIONS} answers to choose from.")
        if len({o.casefold() for o in options}) < len(options):
            raise RunError("Each answer has to be different.")
        agents, _, run, cycle = _society(run_id, cycle)
        audience = audience or {}
        people = [
            i
            for i, a in agents.items()
            if (
                not audience.get("countries")
                or a.get("country") in audience["countries"]
            )
            and (not audience.get("roles") or a["role"] in audience["roles"])
        ]
        if not people:
            raise RunError("Nobody matches that audience.")
        size = int(audience.get("count") or len(people))
        poll_id = str(uuid.uuid4())
        # The same question put to another timeline should reach the same people.
        people = random.Random(seed_for(question)).sample(
            sorted(people), min(size, len(people))
        )
        db.create_poll(
            poll_id,
            run_id=run_id,
            cycle=cycle if run_id else None,
            question=question.strip(),
            options=options,
            audience=audience,
            asked=len(people),
            model=run["model"] or get_llm().config.model,
        )
        self._pool.submit(self._run, poll_id, people)
        return poll_id

    def stop(self, poll_id: str) -> None:
        self._stopped.add(poll_id)

    def _run(self, poll_id: str, people: list[str]) -> None:
        poll = db.get_poll(poll_id)
        if not poll or poll_id in self._stopped:
            db.update_poll(poll_id, status="stopped")
            return
        db.update_poll(poll_id, status="running")
        outcome: dict[str, Any] = {"status": "completed", "error": None}
        try:
            agents, minds, run, cycle = _society(poll["run_id"], poll["cycle"])
            with ThreadPoolExecutor(get_llm().config.concurrency) as pool:
                jobs = {
                    pool.submit(self._one, poll, agents[i], minds[i], run, cycle): i
                    for i in people
                    if i in agents
                }
                for job in as_completed(jobs):
                    if poll_id in self._stopped:
                        outcome["status"] = "stopped"
                        pool.shutdown(wait=False, cancel_futures=True)
                        break
                    agent = agents[jobs[job]]
                    try:
                        choice, reason = job.result()
                    except LLMUnavailable:
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise
                    except LLMError as error:
                        logger.info(
                            "No usable poll answer from %s: %s", agent["id"], error
                        )
                        continue
                    db.save_poll_answer(poll_id, agent, choice, reason)
        except (LLMError, RunError) as error:
            outcome = {"status": "failed", "error": str(error)}
        except Exception:
            logger.exception("Poll %s failed", poll_id)
            outcome = {
                "status": "failed",
                "error": "Unexpected error. See the server log.",
            }
        db.update_poll(poll_id, **outcome)
        self._stopped.discard(poll_id)

    def _one(
        self, poll: dict, agent: dict, mind: dict, run: dict, cycle: int
    ) -> tuple[int, str]:
        if poll["id"] in self._stopped:
            raise LLMError("Stopped.")
        if not poll["run_id"]:
            agent = {**agent, "persona": persona_text(agent["id"])}
        # Models favour the first options they see, so every agent gets their own order.
        options = list(poll["options"])
        seed = seed_for(poll["question"], agent["id"])
        random.Random(seed).shuffle(options)
        reply = get_llm().generate_json(
            system_prompt(agent),
            _context(agent, mind, run, cycle)
            + f"\n\nYou are asked: {poll['question']}\nThe possible answers are:\n"
            + "\n".join(f"- {o}" for o in options)
            + "\n\nAnswer as yourself, as JSON:\nreason: why, one short sentence in the first person\n"
            "choice: the answer you pick, copied exactly",
            {
                "reason": {"type": "string", "maxLength": 300},
                "choice": {"type": "string", "enum": options},
            },
            model=run["model"],
            temperature=run["temperature"],
            max_tokens=200,
            seed=seed,
        )
        return poll["options"].index(reply["choice"]), clean(reply["reason"])


def tally(poll: dict[str, Any]) -> dict[str, Any]:
    """Counts, intervals and the same split by known characteristics."""
    answers = db.get_poll_answers(poll["id"])
    counts = Counter(a["choice"] for a in answers)
    total = len(answers)
    agents = (
        (db.load_checkpoint(poll["run_id"], 0) or {}).get("agents", {})
        if poll["run_id"]
        else {a["id"]: a for a in db.list_agent_rows()}
    )
    split: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for a in answers:
        for by, value in characteristics(agents.get(a["agent_id"], {})).items():
            split[by, value][a["choice"]] += 1
    results = []
    for i, option in enumerate(poll["options"]):
        low, high = wilson(counts[i], total)
        results.append(
            {
                "option": option,
                "count": counts[i],
                "share": round(counts[i] / total, 4) if total else 0,
                "low": round(low, 4),
                "high": round(high, 4),
            }
        )
    return {
        **poll,
        "answered": total,
        "results": results,
        "groups": [
            {
                "by": by,
                "value": value,
                "n": sum(c.values()),
                "counts": [c[i] for i in range(len(poll["options"]))],
            }
            for (by, value), c in sorted(split.items())
            if 5 <= sum(c.values()) < total
        ],
        "answers": answers,
    }


pollster = Pollster()


# ─── Suggestions ─────────────────────────────────────────────────────────────


def suggest(run_id: str | None, cycle: int | None, year: int) -> list[str]:
    """Ideas for a first event, or for a change to a run already under way."""
    if run_id:
        run = db.get_simulation_run(run_id)
        if not run:
            raise RunError("Run not found.")
        cycle = reach(run_id) if cycle is None else cycle
        known = [e["event"] for e in run["schedule"] if e["cycle"] <= cycle]
        rows = db.get_run_responses(run_id, per_page=6, cycle=cycle)["responses"]
        step = step_of(run)
        ask = (
            "This has happened:\n"
            + "\n".join(f"- {e}" for e in known)
            + "\n\nSome people responded:\n"
            + "\n".join(f"- {r['action']}" for r in rows)
            + f"\n\nSuggest three different things an authority, company or community could do next {step} "
            "that might change how people respond."
        )
    else:
        people = db.list_agent_rows()
        places = Counter(a["country"] for a in people if a.get("country")).most_common(
            4
        )
        roles = Counter(a["role"] for a in people).most_common(5)
        ask = (
            f"The year is {year}. The people are mostly "
            f"{', '.join(r for r, _ in roles) or 'ordinary adults'}"
            + (f", living in {', '.join(c for c, _ in places)}" if places else "")
            + ".\n\nSuggest three different events that would make these people decide something: "
            "one about money or work, one about public services, one unexpected."
        )
    reply = get_llm().generate_json(
        "You design scenarios for a social simulation. Each idea is one or two plain sentences "
        "stating what happened, with a specific detail such as an amount, a date or a deadline. "
        "Describe the event only, never how people react.",
        ask + "\nReply as JSON with a list called ideas.",
        {"ideas": {"type": "array", "items": {"type": "string"}}},
        temperature=0.9,
        max_tokens=320,
    )
    ideas = [clean(i)[:400] for i in reply["ideas"] if isinstance(i, str) and clean(i)]
    if not ideas:
        raise LLMError("The model had no suggestions. Try again.")
    return ideas[:3]
