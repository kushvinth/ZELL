"""What one run shows: its frames, how news travelled, and how far to trust it."""

from __future__ import annotations

import math
import random
import re
from collections import Counter, defaultdict
from statistics import fmean
from typing import Any

from app.services import geo
from app.services.population import AGE_BANDS, TRAITS
from app.simulation import db
from app.simulation.executor import EMOTIONS, step_of


def percent(share: float) -> str:
    """Halves round up, as they do on screen."""
    return f"{math.floor(100 * share + 0.5)}%"


def brief(text: str, most: int = 64) -> str:
    """Long texts, where only a line of them fits."""
    return text if len(text) <= most else f"{text[: most - 1].rstrip()}…"


def characteristics(agent: dict[str, Any]) -> dict[str, str]:
    """Known facts to group agents by. Traits were assigned at random."""
    age = agent.get("age")
    band = next(
        (f"{lo} to {hi}" for lo, hi, _ in AGE_BANDS if age and lo <= age <= hi), None
    )
    found = {
        "Country": agent.get("country"),
        "Role": agent.get("role"),
        "Age": band,
        "Character": agent.get("personality_archetype"),
        **{
            name.capitalize(): level
            for name, level in (agent.get("traits") or {}).items()
            if name in TRAITS
        },
    }
    return {k: str(v) for k, v in found.items() if v}


# ─── Playback ────────────────────────────────────────────────────────────────


def frames(run_id: str) -> dict[str, Any]:
    """Every agent's state in every cycle, compact enough to scrub through.

    A state is [emotion index, mood, leaving, trust, destination index], with -1 or
    null where nothing was recorded.
    """
    people = {a["agent_id"]: a for a in db.get_run_agent_nodes(run_id)}
    homes = {i: geo.country_code(a.get("country") or "") for i, a in people.items()}
    places: list[geo.Place] = []
    known: dict[tuple[str, str | None], int] = {}
    out: dict[int, dict[str, list]] = defaultdict(dict)
    for row in db.get_answers(run_id):
        spot = -1
        if row["is_migrating"] and row["migration_destination"]:
            key = (row["migration_destination"], homes.get(row["agent_id"]))
            if key not in known:
                place = geo.find(*key)
                if place and place not in places:
                    places.append(place)
                known[key] = places.index(place) if place else -1
            spot = known[key]
        label = db.emotion_label(row)
        trust = {"increase": 1, "decrease": -1}.get(row["trust_change"], 0)
        out[row["cycle"]][row["agent_id"]] = [
            EMOTIONS.index(label) if label in EMOTIONS else -1,
            row["mood"],
            int(bool(row["is_migrating"])),
            -1 if row["is_less_trusting"] else trust,
            spot,
        ]
    return {
        "run_id": run_id,
        "emotions": EMOTIONS,
        "agents": list(people.values()),
        "places": [{"name": p.name, "lat": p.lat, "lon": p.lon} for p in places],
        "frames": [{"cycle": c, "states": out[c]} for c in sorted(out)],
    }


# ─── How news travelled ──────────────────────────────────────────────────────


def first_heard(run_id: str, cycle: int | None = None) -> dict[int, dict[str, dict]]:
    """For each scheduled event: who learned of it, when, how and from whom."""
    saved = db.checkpoint_cycles(run_id)
    if not saved or saved[-1] == 0:
        return {}
    state = db.load_checkpoint(run_id, min(cycle or saved[-1], saved[-1]))
    contacts: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for e in db.get_exposures(run_id):
        if e["kind"] == "contact":
            contacts[e["agent_id"], e["cycle"]].append(e)
    out: dict[int, dict[str, dict]] = defaultdict(dict)
    for agent_id, mind in state["minds"].items():
        for index, (when, words) in mind["heard"].items():
            how: dict[str, Any] = {
                "cycle": when,
                "via": "told",
                "from": None,
                "words": None,
            }
            if words:
                source = next(
                    (
                        e
                        for e in contacts[agent_id, when]
                        if words.endswith(f"said: “{e['content']}”")
                    ),
                    None,
                )
                how |= (
                    {
                        "via": "contact",
                        "from": source["source_agent_id"],
                        "words": source["content"],
                    }
                    if source
                    else {"via": "news", "words": words.removeprefix("In the news: ")}
                )
            out[int(index)][agent_id] = how
    return dict(out)


def spread(run_id: str) -> dict[str, Any]:
    """How each event reached people, and what the longest chain of retellings did to it."""
    run = db.get_simulation_run(run_id)
    names = {a["agent_id"]: a["agent_name"] for a in db.get_run_agent_nodes(run_id)}
    heard = first_heard(run_id)
    last = max(db.checkpoint_cycles(run_id), default=0)
    events = []
    for index, item in enumerate(run["schedule"]):
        reached = heard.get(index, {})

        def chain(agent_id: str) -> list[str]:
            path = [agent_id]
            while (
                source := reached.get(path[-1], {}).get("from")
            ) and source not in path:
                path.append(source)
            return path[::-1]

        longest = max((chain(a) for a in reached), key=len, default=[])
        events.append(
            {
                "index": index,
                "cycle": item["cycle"],
                "event": item["event"],
                "audience": item.get("audience"),
                "reached": len(reached),
                "of": len(names),
                "curve": [
                    {
                        "cycle": c,
                        **{
                            via: sum(
                                h["via"] == via and h["cycle"] == c
                                for h in reached.values()
                            )
                            for via in ("told", "contact", "news")
                        },
                    }
                    for c in range(item["cycle"], last + 1)
                ],
                "chain": [
                    {"agent_id": a, "name": names.get(a, a), **reached.get(a, {})}
                    for a in longest
                ]
                if len(longest) > 1
                else [],
                "links": [{"agent_id": a, **h} for a, h in reached.items()],
            }
        )
    return {"run_id": run_id, "names": names, "events": events}


# ─── One agent's story ───────────────────────────────────────────────────────


def story(run_id: str, agent_id: str) -> dict[str, Any]:
    """What reached an agent and what they did about it, in order."""
    run = db.get_simulation_run(run_id)
    names = {a["agent_id"]: a["agent_name"] for a in db.get_run_agent_nodes(run_id)}
    inputs: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for e in db.get_exposures(run_id, agent_id=agent_id):
        text = e["content"]
        if e["kind"] == "broadcast":
            text = run["schedule"][e["event"]]["event"]
        inputs[e["cycle"]].append(
            {
                "kind": e["kind"],
                "from": names.get(e["source_agent_id"]),
                "from_id": e["source_agent_id"],
                "text": text,
            }
        )
    return {
        "agent_id": agent_id,
        "run_id": run_id,
        "steps": [
            {**row, "heard": inputs[row["cycle"]]}
            for row in db.get_answers(run_id, agent_id=agent_id)
        ],
    }


# ─── Can this run be trusted? ────────────────────────────────────────────────


def _words(text: str | None) -> frozenset[str]:
    return frozenset(re.findall(r"[^\W\d_]{3,}", (text or "").casefold()))


def _alike(a: frozenset[str], b: frozenset[str]) -> bool:
    return bool(a and b) and len(a & b) / len(a | b) >= 0.6


def health(run_id: str) -> dict[str, Any]:
    """Checks for the ways simulated people go wrong: silence, sameness and loops."""
    run = db.get_simulation_run(run_id)
    rows = db.get_answers(run_id)
    cycles = sorted({r["cycle"] for r in rows})
    if not rows:
        return {"checks": [], "answers": 0}
    planned = run["agent_count"] * len(cycles)
    latest = [r for r in rows if r["cycle"] == cycles[-1]]
    sample = random.Random(0).sample(latest, min(300, len(latest)))
    said = [_words(r["action"]) for r in sample]
    twins = fmean(
        any(_alike(a, b) for j, b in enumerate(said) if i != j)
        for i, a in enumerate(said)
    )
    previous: dict[str, frozenset[str]] = {}
    loops = []
    for r in rows:
        words = _words(r["action"])
        if r["agent_id"] in previous:
            loops.append(_alike(words, previous[r["agent_id"]]))
        previous[r["agent_id"]] = words
    when = f"in {step_of(run)} {cycles[-1]}"
    feeling, count = Counter(db.emotion_label(r) for r in latest).most_common(1)[0]
    checks = [
        {
            "key": "coverage",
            "label": "Usable answers",
            "value": min(1, len(rows) / planned) if planned else 0,
            "ok": len(rows) >= 0.9 * planned,
            "text": f"{len(rows):,} of {planned:,} planned answers were usable.",
            "fix": "Raise the token limit or use a larger model.",
        }
    ]
    if len(sample) >= 5:
        checks += [
            {
                "key": "sameness",
                "label": "Agents acting alike",
                "value": twins,
                "ok": twins <= 0.3,
                "text": f"{percent(twins)} of agents did nearly the same thing as someone else {when}.",
                "fix": "Add written personas, raise the temperature or use a larger model.",
            },
            {
                "key": "one_note",
                "label": "One shared feeling",
                "value": count / len(latest),
                "ok": count / len(latest) <= 0.7,
                "text": f"{percent(count / len(latest))} of agents felt {feeling} {when}.",
                "fix": "Check whether the event leaves room for more than one reaction.",
            },
        ]
    if loops:
        rate = fmean(loops)
        checks.append(
            {
                "key": "loops",
                "label": "Agents repeating themselves",
                "value": rate,
                "ok": rate <= 0.25,
                "text": f"{percent(rate)} of actions repeated the same agent's previous one.",
                "fix": "Schedule another event, so agents have something new to respond to.",
            }
        )
    return {"checks": checks, "answers": len(rows)}
