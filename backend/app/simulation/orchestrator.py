"""Runs societies cycle by cycle, saves each cycle, and branches from any of them."""

from __future__ import annotations

import logging
import random
import re
import threading
import time
import uuid
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any

from app import config
from app.services import analysis
from app.services.llm import LLMError, LLMUnavailable, get_llm
from app.services.personas import as_text, compose, persona_text
from app.services.population import alike
from app.services.search import index_entry
from app.simulation import db, study
from app.simulation.executor import (
    DEFAULT_CONDITIONS,
    NEWS,
    STEPS,
    absorb,
    clean,
    decide,
    new_mind,
    seed_for,
    step_of,
)

logger = logging.getLogger(__name__)

STATIC = (
    "id name age ethnicity role region country lat lon personality_archetype traits persona"
).split()


class RunError(ValueError):
    """The request can't be carried out as asked."""


# ─── Setting up ──────────────────────────────────────────────────────────────


def build_ties(agents: list[dict[str, Any]], seed: int) -> dict[str, list[str]]:
    """Who knows whom: mostly people nearby or alike, plus a few long ties.

    Agents are lined up by country, province and occupation. Each knows the next two
    in line, and about one tie in six is rewired to someone at random. That gives
    the short paths and tight local groups of real acquaintance networks.
    """
    rng = random.Random(seed)
    line = [
        a["id"]
        for a in sorted(
            agents,
            key=lambda a: (a.get("country") or "", a["region"], a["role"], a["id"]),
        )
    ]
    ties: dict[str, set[str]] = {i: set() for i in line}
    for position, agent in enumerate(line):
        for step in (1, 2):
            other = line[(position + step) % len(line)]
            if rng.random() < 0.17:
                other = rng.choice(line)
            if other != agent:
                ties[agent].add(other)
                ties[other].add(agent)
    return {agent: sorted(known) for agent, known in ties.items()}


def check_schedule(items: list[dict[str, Any]], first: int, last: int) -> list[dict]:
    """Validate events and put them in order."""
    schedule = []
    for item in items:
        text = str(item.get("event") or "").strip()
        cycle = int(item.get("cycle") or first)
        if not text:
            raise RunError("Every event needs a description.")
        if len(text) > 2000:
            raise RunError("Keep each event under 2,000 characters.")
        if not first <= cycle <= last:
            raise RunError(f"Events must fall in cycles {first} to {last}.")
        audience = item.get("audience") or {}
        entry: dict[str, Any] = {"cycle": cycle, "event": text}
        kept = {}
        if audience.get("countries"):
            kept["countries"] = [str(c) for c in audience["countries"]]
        if audience.get("roles"):
            kept["roles"] = [str(r) for r in audience["roles"]]
        share = float(audience.get("share") or 1)
        if not 0 < share <= 1:
            raise RunError("The share of agents told first must be 1 to 100%.")
        if share < 1:
            kept["share"] = share
        if kept:
            entry["audience"] = kept
        schedule.append(entry)
    return sorted(schedule, key=lambda e: e["cycle"])


def check_conditions(values: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    limits = {
        "temperature": (-60, 60),
        "wind": (0, 300),
        "rain": (0, 100),
        "conflict": (0, 100),
    }
    for name, (low, high) in limits.items():
        if values.get(name) is not None:
            number = round(float(values[name]))
            if not low <= number <= high:
                raise RunError(f"{name.capitalize()} must be between {low} and {high}.")
            out[name] = number
    step = values.get("step") or DEFAULT_CONDITIONS["step"]
    news = values.get("news") or DEFAULT_CONDITIONS["news"]
    if step not in STEPS or news not in NEWS:
        raise RunError("Unknown cycle length or news setting.")
    return out | {
        "step": step,
        "news": news,
        "contacts": values.get("contacts") is not False,
    }


def _cycles(value: Any, low: int = 1) -> int:
    cycles = int(value)
    if not low <= cycles <= config.MAX_CYCLES:
        raise RunError(f"The last cycle must be between {low} and {config.MAX_CYCLES}.")
    return cycles


def create_run(
    event: str,
    cycles: int,
    year: int,
    *,
    schedule: list[dict[str, Any]] | None = None,
    conditions: dict[str, Any] | None = None,
    sample: int | None = None,
    seed: int | None = None,
    label: str | None = None,
) -> str:
    """Copy the current population into a new run. The population stays untouched."""
    cycles = _cycles(cycles)
    if not 1 <= int(year) <= 9999:
        raise RunError("Choose a year between 1 and 9999.")
    plan = check_schedule(schedule or [{"cycle": 1, "event": event}], 1, cycles)
    agents = db.list_agent_rows()
    if not agents:
        raise RunError("Add agents before starting a run.")
    seed = random.randrange(2**31) if seed is None else int(seed)
    if sample is not None:
        if not 1 <= sample <= len(agents):
            raise RunError(f"Choose a sample between 1 and {len(agents)} agents.")
        if sample < len(agents):
            agents = random.Random(seed).sample(agents, sample)
    for agent in agents:
        agent["persona"] = persona_text(agent["id"])
    llm = get_llm().config
    return db.create_simulation_run(
        plan[0]["event"],
        int(year),
        cycles,
        len(agents),
        schedule=plan,
        conditions=check_conditions(conditions or {}),
        model=llm.model,
        temperature=llm.temperature,
        seed=seed,
        label=label,
        status="queued",
        initial_state=_society(agents, seed),
    )


def _society(agents: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    """Everyone in a run before anything has happened."""
    return {
        "agents": {a["id"]: {k: a.get(k) for k in STATIC} for a in agents},
        "ties": build_ties(agents, seed),
        "minds": {a["id"]: new_mind() for a in agents},
    }


def load_society(run_id: str, cycle: int) -> dict[str, Any]:
    """Everyone in a run as they were at the end of a cycle."""
    base = db.load_checkpoint(run_id, 0)
    state = db.load_checkpoint(run_id, cycle) if cycle else base
    if not base or not state:
        raise RunError(
            "This run has no saved state at that cycle. Runs recorded by older versions "
            "of ZELL can be read but not branched, continued or interviewed."
        )
    return {**base, "minds": state["minds"]}


def reach(run_id: str) -> int:
    """The last cycle this run finished."""
    saved = db.checkpoint_cycles(run_id)
    if not saved:
        raise RunError("This run has no saved state to continue from.")
    return saved[-1]


def fork(
    run_id: str,
    cycle: int,
    *,
    until: int | None = None,
    schedule: list[dict[str, Any]] | None = None,
    conditions: dict[str, Any] | None = None,
    model: str | None = None,
    label: str | None = None,
    repeats: int = 1,
    reruns: int = 1,
) -> list[str]:
    """Branch a run from the end of a cycle.

    `repeats` branches carry the change. Unchanged branches are only added when
    missing: one to match the parent's seed if the parent stopped too early, and
    `reruns` with new seeds, which show how much results move by chance alone.
    """
    parent = db.get_simulation_run(run_id)
    if not parent:
        raise RunError("Run not found.")
    cycle = int(cycle)
    saved: Any = db.checkpoint_cycles(run_id)
    if saved and parent["status"] in ("queued", "running"):
        # A branch waits in line behind this run, so it can leave from anywhere ahead.
        saved = range(parent["cycles"] + 1)
    if cycle not in saved:
        raise RunError("Choose a saved checkpoint to branch from.")
    until = _cycles(until or max(parent["cycles"], cycle + 1), cycle + 1)
    if not (0 <= repeats <= 3 and 0 <= reruns <= 3 and repeats + reruns):
        raise RunError("Choose 1 to 3 changed branches and up to 3 unchanged reruns.")
    past = [e for e in parent["schedule"] if e["cycle"] <= cycle]
    ahead = [e for e in parent["schedule"] if cycle < e["cycle"] <= until]
    # A branch keeps its parent's model and temperature unless told otherwise, so a
    # later settings change can't pass for an effect.
    same = {
        "schedule": past + ahead,
        "conditions": check_conditions(parent["conditions"]),
        "model": parent["model"] or get_llm().config.model,
    }
    changed = {
        "schedule": past
        + (ahead if schedule is None else check_schedule(schedule, cycle + 1, until)),
        "conditions": check_conditions({**parent["conditions"], **(conditions or {})}),
        "model": model or same["model"],
    }
    if repeats and changed == same:
        raise RunError("Change an event or a condition, or run an unchanged repeat.")
    if not label:
        after = {**parent, **changed, "cycles": until, "study_cycle": until}
        label = study.name_of(study.difference(parent, after)) or None
    if not changed["schedule"]:
        raise RunError("A branch needs at least one event.")

    siblings = [
        r
        for r in db.list_simulation_runs()
        if r["parent_run_id"] == run_id
        and r["fork_cycle"] == cycle
        and r["arm"] == "unchanged"
        and r["cycles"] >= until
        and r["status"] in ("queued", "running", "completed")
    ]
    covered = until in saved
    # Pair branch n with unchanged rerun n by giving both the same seed.
    new_seeds = [seed_for(parent["seed"], cycle, "rerun", n) for n in range(1, 4)]
    plans = [
        ("changed", s, changed, label) for s in [parent["seed"], *new_seeds][:repeats]
    ]
    baseline = [parent["seed"]] if repeats and not covered else []
    wanted = baseline + new_seeds[: max(reruns, repeats - 1)]
    plans += [
        ("unchanged", s, same, parent["label"])
        for s in wanted
        if s not in {r["seed"] for r in siblings}
    ]
    study_id = str(uuid.uuid4())
    people = len(db.load_checkpoint(run_id, 0)["agents"])
    if not plans:
        raise RunError("The requested unchanged reruns are already available.")
    return [
        db.create_simulation_run(
            parent["event_name"],
            parent["year"],
            until,
            people,
            parent_run_id=run_id,
            fork_cycle=cycle,
            study_id=study_id,
            study_cycle=until,
            arm=arm,
            label=name,
            temperature=parent["temperature"],
            seed=seed,
            **plan,
            status="queued",
        )
        for arm, seed, plan, name in plans
    ]


def repeat(run_id: str, people: int, seed: int | None = None) -> list[str]:
    """Run a study again with other people: the original, then what was tried on it.

    The new group has the same mix of countries, ages and roles, and nothing else
    changes. Given a branch, only that change is tried again.
    """
    runs = {r["run_id"]: r for r in reversed(db.list_simulation_runs())}
    path = [run_id] if run_id in runs else []
    while path and runs[path[-1]]["parent_run_id"] in runs:
        path.append(runs[path[-1]]["parent_run_id"])
    first = db.load_checkpoint(path[-1], 0) if path else None
    if not first:
        raise RunError(
            "ZELL has no record of who took part, so this can't be repeated."
        )
    if not study.MIN_AGENTS <= people <= config.MAX_POPULATION:
        raise RunError(
            f"Choose between {study.MIN_AGENTS} and {config.MAX_POPULATION:,} people."
        )
    seed = random.randrange(2**31) if seed is None else int(seed)
    before = list(first["agents"].values())
    agents = alike(before, people, seed)
    if any(a.get("persona") for a in before):
        for agent in agents:
            agent["persona"] = None  # Written when the run starts, like the first time.
    root = runs[path[-1]]
    study_of = root["repeat_of"] or root["run_id"]
    nth = 1 + sum(r["repeat_of"] == study_of for r in runs.values())
    name = root["label"] or analysis.brief(root["event_name"], 100)
    name = re.sub(r"^Repeat( \d+)? of ", "", name)
    new = db.create_simulation_run(
        root["event_name"],
        root["year"],
        root["cycles"],
        people,
        schedule=root["schedule"],
        conditions=root["conditions"],
        model=root["model"],
        temperature=root["temperature"],
        seed=seed,
        # The part that tells repeats apart comes first, since long names get cut.
        label=f"Repeat {nth} of {name}" if nth > 1 else f"Repeat of {name}",
        repeat_of=study_of,
        status="queued",
        initial_state=_society(agents, seed),
    )
    made = [new]
    wanted = {runs[i]["study_id"] for i in path[:-1]}

    def again(old: str, onto: str) -> None:
        """Branch the new run wherever the old one was."""
        tried: dict[str, dict[str, Any]] = {}
        for run in runs.values():
            if (
                run["parent_run_id"] == old
                and run["arm"] == "changed"
                and (not wanted or run["study_id"] in wanted)
            ):
                tried.setdefault(run["study_id"], run)
        for option in tried.values():
            arms = study.arms_of(option, runs[old])
            seeds = {a["seed"] for a in arms if a["arm"] == "unchanged"}
            ids = fork(
                onto,
                option["fork_cycle"],
                until=option["study_cycle"],
                schedule=[
                    e for e in option["schedule"] if e["cycle"] > option["fork_cycle"]
                ],
                conditions=option["conditions"],
                model=option["model"],
                label=option["label"],
                repeats=sum(a["arm"] == "changed" for a in arms),
                # Without a rerun, nothing says how far results move by chance.
                reruns=min(3, max(1, len(seeds - {runs[old]["seed"]}))),
            )
            db.update_run(ids[0], repeat_of=option["repeat_of"] or option["run_id"])
            made.extend(ids)
            again(option["run_id"], ids[0])

    try:
        again(root["run_id"], new)
    except Exception:
        db.delete_runs(made)  # Half a study would only be in the way.
        raise
    return made


# ─── Running ─────────────────────────────────────────────────────────────────


def _hears(item: dict[str, Any], agent: dict[str, Any], seed: int) -> bool:
    """Whether an event is announced to this agent directly."""
    audience = item.get("audience") or {}
    if audience.get("countries") and agent.get("country") not in audience["countries"]:
        return False
    if audience.get("roles") and agent["role"] not in audience["roles"]:
        return False
    draw = seed_for(seed, "audience", item["cycle"], item["event"], agent["id"]) / 2**31
    return draw < audience.get("share", 1)


def brief_agent(
    agent: dict[str, Any],
    society: dict[str, Any],
    run: dict[str, Any],
    cycle: int,
    bulletins: dict[str, str],
) -> tuple[dict[str, Any], list[tuple]]:
    """Work out what reaches one agent this cycle, and record where it came from."""
    minds, seen = society["minds"], []
    mind = minds[agent["id"]]
    conditions = {**DEFAULT_CONDITIONS, **run["conditions"]}
    schedule = run["schedule"]
    brief: dict[str, Any] = {
        "events": [],
        "broadcasts": [],
        "known": [],
        "news": [],
        "contacts": [],
    }
    for index, item in enumerate(schedule):
        if past := mind["heard"].get(str(index)):
            brief["known"].append((past[0], past[1] or item["event"]))
        elif item["cycle"] == cycle and _hears(item, agent, run["seed"]):
            brief["events"].append(item["event"])
            brief["broadcasts"].append(index)
            seen.append(("broadcast", None, index, None))
    brief["known"] = brief["known"][-3:]
    for place in ("World", agent.get("country") or ""):
        if text := bulletins.get(place):
            brief["news"].append(text)
            seen.append(("news", None, None, text))
    if conditions["contacts"]:
        talking = [i for i in society["ties"][agent["id"]] if minds[i]["said"]]
        rng = random.Random(seed_for(run["seed"], "contacts", cycle, agent["id"]))
        for other in rng.sample(talking, min(2, len(talking))):
            known = [int(i) for i in minds[other]["heard"]]
            text = minds[other]["said"]
            brief["contacts"].append((other, society["agents"][other]["name"], text))
            seen.append(("contact", other, max(known, default=None), text))
    return brief, seen


def _links(
    agent: dict[str, Any], decision: dict[str, Any], society: dict[str, Any]
) -> list[tuple[str, str, str]]:
    """Mentions of people this agent knows. Nobody else could be meant."""
    text = " ".join(decision[k] or "" for k in ("thoughts", "action", "plan", "said"))
    target = (decision["trust_target"] or "").casefold()
    out = []
    for other in society["ties"][agent["id"]]:
        name = society["agents"][other]["name"]
        if name.casefold() in target:
            kind = "trusts_less" if decision["is_less_trusting"] else "trusts_more"
            out.append((other, kind, decision["trust_shift"] or ""))
        elif (at := text.casefold().find(name.casefold())) >= 0:
            out.append((other, "mentioned", text[max(0, at - 80) : at + 80].strip()))
    return out


class Orchestrator:
    """Runs one society at a time. Everything else waits in line."""

    def __init__(self) -> None:
        self._line: deque[str] = deque()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._busy = False
        self._current: str | None = None
        self._clear()

    def _clear(self) -> None:
        self.run: dict[str, Any] | None = None
        self.cycle = self.answered = self.missing = 0
        self.phase = "idle"
        self.latest: list[dict[str, Any]] = []
        self._began = time.monotonic()
        self._asked = 0

    # ── Queue ────────────────────────────────────────────────────────────────

    def submit(self, run_ids: list[str]) -> None:
        with self._lock:
            self._line.extend(run_ids)
            if not self._busy:
                self._busy = True
                threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        while True:
            with self._lock:
                self._current = self._line.popleft() if self._line else None
                self._stop.clear()
                if not self._current:
                    self._busy = False
                    return
            try:
                self.execute(self._current)
            except Exception:
                logger.exception("Could not finish run %s", self._current)
                self._clear()

    def is_active(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._line or run_id == self._current

    def stop(self, run_id: str | None = None) -> bool:
        """Stop one run, or everything. Finished cycles are kept."""
        with self._lock:
            waiting = [i for i in self._line if run_id in (None, i)]
            if run_id and (after := db.descendants(run_id)):
                # Branches that leave from a cycle this run will no longer get to.
                waiting += [
                    i
                    for i in self._line
                    if i in after
                    and db.get_simulation_run(i)["fork_cycle"] > reach(run_id)
                ]
            self._line = deque(i for i in self._line if i not in waiting)
            current = self._current and run_id in (None, self._current)
            if current:
                self._stop.set()
            for i in waiting:
                db.update_run(i, status="stopped", completed_at=db.now())
            return bool(waiting or current)

    def resume(self, run_id: str, cycles: int | None = None) -> None:
        """Pick up from the last finished cycle, optionally running for longer."""
        with self._lock:
            run = db.get_simulation_run(run_id)
            if not run:
                raise RunError("Run not found.")
            if self.is_active(run_id):
                raise RunError("This run is already in progress.")
            done = reach(run_id)
            last = _cycles(cycles or run["cycles"], done + 1)
            if run["study_cycle"] and last < run["study_cycle"]:
                raise RunError("A branch must reach its experiment's comparison cycle.")
            if db.descendants(run_id) and last < run["cycles"]:
                raise RunError(
                    "A run with branches can only keep or extend its horizon."
                )
            db.update_run(
                run_id, status="queued", cycles=last, error=None, completed_at=None
            )
            self.submit([run_id])

    def status(self) -> dict[str, Any]:
        run = self.run
        with self._lock:
            waiting = [self._current] if self._current and not run else []
            waiting += self._line
        out: dict[str, Any] = {
            "is_running": bool(run),
            "stopping": self._stop.is_set() and bool(run),
            "queue": waiting,
            "run_id": None,
            "current_event": "",
            "current_cycle": 0,
            "total_cycles": 0,
            "completed_agents": 0,
            "total_agents": 0,
        }
        if run:
            left = (
                (run["cycles"] - self.cycle + 1) * run["agent_count"]
                - self.answered
                - self.missing
            )
            done = self._asked
            pace = (time.monotonic() - self._began) / done if done else None
            out |= {
                "run_id": run["run_id"],
                "current_event": run["event_name"],
                "label": run["label"],
                "arm": run["arm"],
                "first_cycle": run["fork_cycle"] or 0,
                "current_cycle": self.cycle,
                "total_cycles": run["cycles"],
                "completed_agents": self.answered,
                "total_agents": run["agent_count"],
                "missing": self.missing,
                "phase": self.phase,
                "seconds_per_answer": round(pace, 2) if pace else None,
                "eta_seconds": max(0, round(pace * left)) if pace else None,
                "latest": self.latest,
            }
        return out

    # ── One run ──────────────────────────────────────────────────────────────

    def execute(self, run_id: str) -> None:
        """Run every unfinished cycle. Safe to call again after an interruption."""
        run = db.get_simulation_run(run_id)
        if not run:
            return
        self._clear()
        self.run = run
        outcome: dict[str, Any] = {"status": "completed", "error": None}
        try:
            done = reach(run_id)
            if done < (run["fork_cycle"] or 0):
                raise RunError(
                    f"The run this branches from stopped before the end of "
                    f"{step_of(run)} {run['fork_cycle']}. Resume that one first."
                )
            db.truncate_run(run_id, done)
            society = load_society(run_id, done)
            db.update_run(run_id, status="running")
            self._introduce(run, society)
            for cycle in range(done + 1, run["cycles"] + 1):
                if self._stop.is_set():
                    break
                self.cycle, self.answered, self.missing = cycle, 0, 0
                self._cycle(run, society, cycle)
            if self._stop.is_set():
                outcome["status"] = "stopped"
        except (LLMError, RunError) as error:
            outcome = {"status": "failed", "error": str(error)}
        except Exception:
            logger.exception("Run %s failed", run_id)
            outcome = {
                "status": "failed",
                "error": "Unexpected error. See the server log.",
            }
        if outcome["status"] != "completed":
            db.truncate_run(run_id, reach(run_id))
        db.update_run(run_id, completed_at=db.now(), **outcome)
        self._clear()

    def _introduce(self, run: dict[str, Any], society: dict[str, Any]) -> None:
        """Write the personas of people who were drawn for this run alone."""
        new = [a for a in society["agents"].values() if a.get("persona", "") is None]
        if not new:
            return
        if run["parent_run_id"]:
            raise RunError(
                "The run this branches from was stopped before it began. Resume that one first."
            )
        self.phase = "people"

        def meet(agent: dict[str, Any]) -> None:
            if self._stop.is_set():
                return
            try:
                agent["persona"] = as_text(compose(agent))
            except LLMUnavailable:
                self._stop.set()
                raise
            except LLMError as error:
                logger.info("No persona for %s: %s", agent["id"], error)
                agent["persona"] = ""  # Their circumstances still set them apart.

        try:
            with ThreadPoolExecutor(get_llm().config.concurrency) as pool:
                for _ in pool.map(meet, new):
                    self._asked += 1
                    self.answered += 1
        finally:
            db.save_checkpoint(run["run_id"], 0, society)

    def _cycle(self, run: dict[str, Any], society: dict[str, Any], cycle: int) -> None:
        run_id = run["run_id"]
        self.phase = "news"
        bulletins = self._news(run, society, cycle - 1)
        if self._stop.is_set():
            return
        self.phase = "answers"
        briefs, exposures = {}, []
        for agent in society["agents"].values():
            brief, seen = brief_agent(agent, society, run, cycle, bulletins)
            briefs[agent["id"]] = brief
            exposures += [(run_id, cycle, agent["id"], *row) for row in seen]
        db.save_exposures(exposures)

        decisions: dict[str, dict[str, Any]] = {}
        workers = get_llm().config.concurrency
        with ThreadPoolExecutor(workers) as pool:
            waiting = iter(society["agents"].values())
            asked: dict[Any, dict[str, Any]] = {}
            try:
                while True:
                    # Ask only as many as can be answered now, so stopping is quick.
                    while len(asked) < workers and not self._stop.is_set():
                        agent = next(waiting, None)
                        if agent is None:
                            break
                        mind = society["minds"][agent["id"]]
                        brief = briefs[agent["id"]]
                        job = pool.submit(decide, agent, mind, run, cycle, brief)
                        asked[job] = agent
                    if not asked:
                        break
                    for job in wait(asked, return_when=FIRST_COMPLETED).done:
                        agent = asked.pop(job)
                        self._asked += 1
                        try:
                            decision = job.result()
                        except LLMUnavailable:
                            raise
                        except LLMError as error:
                            self.missing += 1
                            logger.info(
                                "No usable answer from %s: %s", agent["id"], error
                            )
                            continue
                        decisions[agent["id"]] = decision
                        self._record(run_id, cycle, agent, decision, society)
            except LLMUnavailable:
                self._stop.set()
                for job in asked:
                    job.cancel()
                raise
        if self._stop.is_set():
            return
        if len(decisions) < len(society["agents"]) / 2:
            raise RunError(
                f"Only {len(decisions)} of {len(society['agents'])} agents gave a usable "
                f"answer in {step_of(run)} {cycle}. Try a larger model or a higher token limit."
            )
        self._spread(society, cycle, briefs)
        for agent_id, decision in decisions.items():
            absorb(society["minds"][agent_id], cycle, decision)
        db.save_checkpoint(run_id, cycle, {"minds": society["minds"]})
        for row in db.get_search_entries(run_id, cycle=cycle):
            index_entry(row)

    def _spread(
        self,
        society: dict[str, Any],
        cycle: int,
        briefs: dict[str, dict[str, Any]],
    ) -> None:
        """Update who knows what, from what everyone knew when the cycle began."""
        minds = society["minds"]
        before = {i: set(m["heard"]) for i, m in minds.items()}
        public = {i for heard in before.values() for i in heard}
        for agent_id, brief in briefs.items():
            # Someone told by a friend knows what the friend said, not the original
            # wording. A bulletin tells everyone who gets it what it covers.
            learned: dict[str, str | None] = {str(i): None for i in brief["broadcasts"]}
            for text in brief["news"][:1]:
                learned = {i: f"In the news: {text}" for i in public} | learned
            for other, name, text in brief["contacts"]:
                learned = {i: f"{name} said: “{text}”" for i in before[other]} | learned
            for index, words in learned.items():
                minds[agent_id]["heard"].setdefault(index, [cycle, words])

    def _record(
        self,
        run_id: str,
        cycle: int,
        agent: dict[str, Any],
        decision: dict[str, Any],
        society: dict[str, Any],
    ) -> None:
        response_id = db.save_agent_response(
            run_id,
            agent["id"],
            agent["name"],
            agent["role"],
            agent["region"],
            cycle,
            decision,
        )
        text = " ".join(
            decision[k]
            for k in (
                "thoughts",
                "action",
                "plan",
                "said",
                "migration_intent",
                "trust_shift",
            )
            if decision[k]
        )
        db.save_search_entry(run_id, response_id, agent["id"], text)
        for other, kind, context in _links(agent, decision, society):
            db.save_agent_relationship(
                run_id,
                agent["id"],
                agent["name"],
                other,
                society["agents"][other]["name"],
                kind,
                context=context,
                cycle=cycle,
            )
        self.answered += 1
        entry = {
            "agent_id": agent["id"],
            "name": agent["name"],
            "emotion": decision["emotion"],
            "text": decision["action"],
            "leaving": decision["is_migrating"],
        }
        self.latest = [entry, *self.latest[:5]]

    # ── News ─────────────────────────────────────────────────────────────────

    def _news(
        self, run: dict[str, Any], society: dict[str, Any], cycle: int
    ) -> dict[str, str]:
        """Bulletins about the cycle that just ended, written once and then reused."""
        tone = {**DEFAULT_CONDITIONS, **run["conditions"]}["news"]
        if cycle < 1 or tone == "off":
            return {}
        inherited = cycle <= (run["fork_cycle"] or 0)
        stored = {
            b["place"]: b["content"]
            for b in db.get_bulletins(run["run_id"])
            if b["cycle"] == cycle
        }
        parent = db.get_simulation_run(run["parent_run_id"]) if inherited else None
        same_tone = not parent or (
            {**DEFAULT_CONDITIONS, **parent["conditions"]}["news"] == tone
        )
        if stored and same_tone:
            return stored
        rows = db.get_run_responses(run["run_id"], per_page=100_000, cycle=cycle)[
            "responses"
        ]
        people = society["agents"]
        sizes = Counter(people[r["agent_id"]].get("country") for r in rows)
        places = [c for c, n in sizes.most_common(3) if c and n >= 5 and n < len(rows)]
        out = {}
        for place in ["World", *places]:
            if self._stop.is_set():
                break
            about = [
                r
                for r in rows
                if place in ("World", people[r["agent_id"]].get("country"))
            ]
            if about:
                out[place] = write_bulletin(run, place, about, tone, cycle)
                # An inherited cycle belongs to the parent, so a branch that changes
                # the tone keeps its own version in memory only.
                if not inherited:
                    db.save_bulletin(run["run_id"], cycle, place, out[place])
        return out


def write_bulletin(
    run: dict[str, Any], place: str, rows: list[dict[str, Any]], tone: str, cycle: int
) -> str:
    """Two sentences of news based on what agents did, with the counts supplied."""
    total = len(rows)
    leaving = sum(r["is_migrating"] for r in rows)
    doubting = sum(r["is_less_trusting"] for r in rows)
    facts = (
        f"{leaving} of {total} people said they had decided to leave home. "
        f"{doubting} of {total} lost trust in someone or something."
    )
    rng = random.Random(seed_for(run["seed"], "news", cycle, place))
    quotes = "\n".join(
        f"- {r['agent_name']}, {r['agent_role']}: {r['action']}"
        for r in rng.sample(rows, min(8, total))
    )
    known = [e["event"] for e in run["schedule"] if e["cycle"] <= cycle]
    try:
        text = get_llm().generate(
            f"You write the news for {'an international broadcaster' if place == 'World' else place}. "
            f"{NEWS[tone]} Use only the facts given. Do not invent numbers, names or quotes.",
            "What happened:\n"
            + "\n".join(f"- {e}" for e in known)
            + f"\n\nWhat people did:\n{quotes}\n\nCounts: {facts}\n\n"
            "Write the bulletin in two short sentences. No headline.",
            model=run["model"],
            max_tokens=120,
            seed=seed_for(run["seed"], "bulletin", cycle, place),
        )
        return clean(text)[:500]
    except LLMUnavailable:
        raise
    except LLMError:
        return facts


orchestrator = Orchestrator()
