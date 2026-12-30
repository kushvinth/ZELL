"""Compare timelines: what a change did, and whether chance could explain it.

A branch shares its past with an unchanged control, so each agent is compared with
themselves. Unchanged runs with other seeds show how far results drift when nothing
changes. A difference counts as clear only if it is larger than any drift seen and its
interval, widened for that drift, leaves out zero.

Simulated with 8 to 300 agents and no real effect, that rule calls 1 to 6% of single
cycles clear, and up to 9% of averages over cycles in large groups with one rerun.
"""

from __future__ import annotations

import math
from collections import defaultdict
from itertools import combinations
from statistics import fmean, stdev, variance
from typing import Any, Callable, NamedTuple

from app.services import analysis
from app.simulation import db
from app.simulation.executor import DEFAULT_CONDITIONS, step_of

Answers = dict[str, dict[int, dict[str, Any]]]  # agent -> cycle -> row

METRICS: dict[str, tuple[str, Callable[[dict[str, Any]], float | None]]] = {
    "leaving": ("Leaving home", lambda r: float(r["is_migrating"] or 0)),
    "trust_fell": ("Lost trust", lambda r: float(r["is_less_trusting"] or 0)),
    "trust_rose": ("Gained trust", lambda r: float(r["trust_change"] == "increase")),
    "mood": ("Mood", lambda r: r["mood"]),
}
MIN_AGENTS = 5  # Below this, an interval says more about luck than about agents.


# ─── Statistics ──────────────────────────────────────────────────────────────


def t_quantile(v: int) -> float:
    """The 97.5% point of Student's t: a table, then its expansion in 1/v."""
    if v <= 4:
        return (12.706, 4.303, 3.182, 2.776)[v - 1]
    z = 1.959964
    return (
        z
        + (z**3 + z) / (4 * v)
        + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * v**2)
        + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * v**3)
    )


class Drift(NamedTuple):
    """How far unchanged runs move apart when nothing is changed."""

    largest: dict[str, float]  # Per measure, the largest gap between two of them.
    seen: float = 0.0  # The squares of those gaps, added up,
    luck: float = 0.0  # and what they would come to if only individual luck varied.
    freedom: int = 0  # Degrees of freedom behind `seen`.

    @property
    def widen(self) -> float:
        """How much more unchanged runs vary than individual luck explains."""
        return math.sqrt(max(1.0, self.seen / self.luck)) if self.luck else 1.0


def interval(gaps: list[float], drift: Drift | None = None) -> tuple[float, float]:
    """95% interval for the mean of paired differences, widened for whole-run drift."""
    n, middle = len(gaps), fmean(gaps)
    if n < 2:
        return -math.inf, math.inf
    widen, freedom = 1.0, n - 1
    if drift and drift.widen > 1:
        widen, freedom = drift.widen, min(freedom, drift.freedom)
    half = t_quantile(freedom) * widen * stdev(gaps) / math.sqrt(n)
    return middle - half, middle + half


def judge(
    gaps: list[float], drift: float | None, runs: Drift | None = None
) -> dict[str, Any]:
    """Effect, interval and verdict for one measure."""
    if not gaps:
        return {"effect": None, "low": None, "high": None, "verdict": "none"}
    effect = fmean(gaps)
    low, high = interval(gaps, runs)
    if len(gaps) < MIN_AGENTS:
        verdict = "small"
    elif not any(gaps):
        verdict = "same"
    elif low <= 0 <= high or (drift is not None and abs(effect) <= drift + 1e-9):
        verdict = "chance"
    elif drift is None:
        verdict = "unchecked"
    else:
        verdict = "clear"
    return {
        "effect": round(effect, 4),
        "low": round(low, 4) if math.isfinite(low) else None,
        "high": round(high, 4) if math.isfinite(high) else None,
        "verdict": verdict,
    }


def paired(
    a: Answers, b: Answers, cycles: list[int], value: Callable[[dict], float | None]
) -> tuple[dict[str, float], float | None, float | None]:
    """Each agent's average difference, and both averages over the same cells."""
    gaps, left, right = {}, [], []
    for person in a.keys() & b.keys():
        cells = [
            (value(a[person][c]), value(b[person][c]))
            for c in cycles
            if c in a[person] and c in b[person]
        ]
        cells = [(x, y) for x, y in cells if x is not None and y is not None]
        if cells:
            gaps[person] = fmean(x - y for x, y in cells)
            left += [x for x, _ in cells]
            right += [y for _, y in cells]
    return gaps, fmean(left) if left else None, fmean(right) if right else None


# ─── Loading ─────────────────────────────────────────────────────────────────


def answers(run_id: str) -> Answers:
    out: Answers = defaultdict(dict)
    for row in db.get_answers(run_id):
        out[row["agent_id"]][row["cycle"]] = row
    return dict(out)


def difference(parent: dict[str, Any], branch: dict[str, Any]) -> dict[str, Any]:
    """What a branch changed about its parent."""
    until = branch["study_cycle"] or branch["cycles"]
    before, after = (
        {
            (e["cycle"], e["event"]): {"index": i, **e}
            for i, e in enumerate(run["schedule"])
            if e["cycle"] <= until
        }
        for run in (parent, branch)
    )
    old = {**DEFAULT_CONDITIONS, **parent["conditions"]}
    new = {**DEFAULT_CONDITIONS, **branch["conditions"]}
    return {
        "added": [e for key, e in after.items() if key not in before],
        "removed": [e for key, e in before.items() if key not in after],
        "retold": [
            {**e, "before": before[key].get("audience")}
            for key, e in after.items()
            if key in before and before[key].get("audience") != e.get("audience")
        ],
        "conditions": {
            k: [old.get(k), new.get(k)]
            for k in sorted({*old, *new})
            if old.get(k) != new.get(k)
        },
        "model": [parent["model"], branch["model"]]
        if parent["model"] and branch["model"] != parent["model"]
        else None,
    }


def told(audience: dict[str, Any] | None) -> str:
    """Who hears an event first, such as “everyone” or “Nurse in Japan (50%)”."""
    who = [", ".join((audience or {}).get(k) or []) for k in ("roles", "countries")]
    who = " in ".join(filter(None, who))
    share = (audience or {}).get("share")
    if not share:
        return who or "everyone"
    share = analysis.percent(share)
    return f"{who} ({share})" if who else f"{share} of people"


def setting(name: str, value: Any) -> str:
    """The value of a condition, with its unit."""
    if value is None:
        return "not set"
    if isinstance(value, bool):
        return "on" if value else "off"
    units = {"temperature": " °C", "wind": " km/h", "rain": "%", "conflict": "%"}
    return f"{value}{units.get(name, '')}"


def _condition(name: str) -> str:
    return {"step": "Cycle length", "contacts": "Word of mouth"}.get(
        name, name.capitalize()
    )


def changes(change: dict[str, Any], step: str) -> list[str]:
    """What a branch changed, in sentences."""
    out = [
        f"“{e['event']}” was added in {step} {e['cycle']}"
        + (f", told to {told(e['audience'])}." if e.get("audience") else ".")
        for e in change["added"]
    ]
    out += [
        f"“{e['event']}” was removed from {step} {e['cycle']}."
        for e in change["removed"]
    ]
    out += [
        f"“{e['event']}” was told to {told(e.get('audience'))} instead of {told(e['before'])}."
        for e in change["retold"]
    ]
    out += [
        f"{_condition(k)} went from {setting(k, a)} to {setting(k, b)}."
        for k, (a, b) in change["conditions"].items()
    ]
    if change["model"]:
        out.append("The model went from {} to {}.".format(*change["model"]))
    return out


def name_of(change: dict[str, Any]) -> str:
    """A branch nobody named is called after what it changed."""
    parts = (
        [e["event"] for e in change["added"]]
        or [f"Without: {e['event']}" for e in change["removed"]]
        or [
            f"Told to {told(e.get('audience'))}: {e['event']}" for e in change["retold"]
        ]
        or [
            f"{_condition(k)} {setting(k, new)}"
            for k, (_, new) in change["conditions"].items()
        ]
        or [str(m) for m in (change["model"] or [])[1:]]
    )
    return analysis.brief(
        ", ".join(" ".join(p.split()).rstrip(".") for p in parts), 120
    )


def arms_of(run: dict[str, Any], parent: dict[str, Any]) -> list[dict[str, Any]]:
    """Every timeline that takes part, with how far each one got."""
    horizon = run["study_cycle"] or run["cycles"]
    last = db.last_cycles()
    group = [
        r
        for r in reversed(db.list_simulation_runs())
        if r["parent_run_id"] == parent["run_id"]
        and r["fork_cycle"] == run["fork_cycle"]
        and (
            r["study_id"] == run["study_id"]
            or (r["arm"] == "unchanged" and r["cycles"] >= horizon)
        )
    ]
    reached = last.get(parent["run_id"], 0)
    if reached > run["fork_cycle"]:
        group.append({**parent, "arm": "unchanged", "original": True})
    order = {"changed": 0, "unchanged": 1}
    return sorted(
        (
            {**r, "last_cycle": max(last.get(r["run_id"], 0), run["fork_cycle"])}
            for r in group
        ),
        # The first changed arm shares the parent's seed, so its past and luck match.
        key=lambda r: (order[r["arm"]], r["seed"] != parent["seed"]),
    )


# ─── Comparison ──────────────────────────────────────────────────────────────


def compare(run: dict[str, Any], window: str = "last") -> dict[str, Any]:
    """Everything the comparison page shows. `window` is last (cycle) or all (since the fork)."""
    parent = db.get_simulation_run(run["parent_run_id"])
    if not parent:
        raise db.NotFound("The run this branch came from is gone.")
    fork, horizon = run["fork_cycle"], run["study_cycle"] or run["cycles"]
    arms = arms_of(run, parent)
    changed = [a for a in arms if a["arm"] == "changed"]
    unchanged = [a for a in arms if a["arm"] == "unchanged"]
    pairs = _controls(changed, unchanged, horizon)
    data = {a["run_id"]: answers(a["run_id"]) for a in arms}
    found = _measure(data, pairs, unchanged, fork, horizon, window)
    through, gaps = found.cycle, found.gaps
    result: dict[str, Any] = {
        "parent": {
            k: parent[k]
            for k in ("run_id", "event_name", "label", "year", "cycles", "status")
        },
        "study_id": run["study_id"],
        "fork_cycle": fork,
        "horizon": horizon,
        "cycle": through,
        "window": window,
        "change": difference(parent, changed[0]) if changed else None,
        "arms": [
            {
                k: a.get(k)
                for k in (
                    "run_id arm seed status label last_cycle error original model".split()
                )
            }
            for a in arms
        ],
        "pairs": [
            {"changed_id": a["run_id"], "control_id": b["run_id"], "seed": a["seed"]}
            for a, b in pairs
        ],
        "agents": 0,
        "effects": found.effects,
        "finding": None,
        "curve": _curve(data, arms, pairs, fork, through),
        "groups": [],
        "people": [],
        "reach": None,
        "repeatable": None,
        "widened": round(found.drift.widen, 2),
        "notes": [],
    }
    if not found.pairs:
        return result
    result["finding"] = finding(result["effects"])
    first, control = found.pairs[0]
    society = db.load_checkpoint(first["run_id"], 0) or {"agents": {}}
    result["agents"] = len(gaps["leaving"])
    result["groups"] = _groups(society["agents"], gaps)
    heard = _reached(result["change"], first["run_id"], through)
    result["repeatable"] = _repeatable(
        data, first, control, fork, bool(result["change"]["conditions"])
    )
    result["people"] = _people(
        society["agents"], gaps, heard, data, found.pairs[0], through
    )
    result["reach"] = _reach_summary(result["people"], heard is not None)
    result["notes"] = _notes(result, step_of(run), found.unchanged, found.pairs)
    return result


def options(
    parent: dict[str, Any], window: str = "last", against: str | None = None
) -> dict[str, Any]:
    """Every change tried on a run, side by side.

    Each is measured against its own control, or against one of the others. Whether two
    intervals overlap can't settle which option is better, so those two are paired as well.
    """
    tried: dict[str, dict[str, Any]] = {}
    for run in reversed(db.list_simulation_runs()):
        if run["parent_run_id"] == parent["run_id"] and run["arm"] == "changed":
            tried.setdefault(run["study_id"], run)
    groups = {run["run_id"]: arms_of(run, parent) for run in tried.values()}
    rival = next((r for r in tried.values() if r["run_id"] == against), None)
    if against and not rival:
        raise db.NotFound("That option isn't part of this study.")
    base = groups[against] if rival else []
    data = {i: answers(i) for i in {a["run_id"] for g in groups.values() for a in g}}
    out = []
    for run in tried.values():
        if run is rival:
            continue
        arms = groups[run["run_id"]]
        changed = [a for a in arms if a["arm"] == "changed"]
        unchanged = [
            *{a["run_id"]: a for a in arms + base if a["arm"] == "unchanged"}.values()
        ]
        fork, horizon = run["fork_cycle"], run["study_cycle"] or run["cycles"]
        if rival:
            twins = {b["seed"]: b for b in base if b["arm"] == "changed"}
            pairs = [(a, twins[a["seed"]]) for a in changed if a["seed"] in twins]
            fork = max(fork, rival["fork_cycle"])
        else:
            pairs = _controls(changed, unchanged, horizon)
        found = _measure(data, pairs, unchanged, fork, horizon, window)
        out.append(
            {
                "run_id": run["run_id"],
                "label": run["label"] or run["event_name"],
                "status": run["status"],
                "cycle": found.cycle,
                "agents": len(found.gaps.get("leaving", ())),
                "effects": found.effects,
            }
        )
    name = rival and (rival["label"] or rival["event_name"])
    return {"against": against, "options": out, "finding": _standing(out, name)}


def repeats(run: dict[str, Any], window: str = "last") -> dict[str, Any]:
    """The same change in every repeat of its study, and over everyone at once.

    Each study has its own people, so their differences can be judged as one large group.
    Its unchanged runs drift independently too, and so partly cancel out.
    """
    first = run["repeat_of"] or run["run_id"]
    studies, found = [], []
    for r in reversed(db.list_simulation_runs()):
        parent = first in (r["run_id"], r["repeat_of"]) and db.get_simulation_run(
            r["parent_run_id"]
        )
        if not parent:
            continue
        arms = arms_of(r, parent)
        changed = [a for a in arms if a["arm"] == "changed"]
        unchanged = [a for a in arms if a["arm"] == "unchanged"]
        horizon = r["study_cycle"] or r["cycles"]
        measured = _measure(
            {a["run_id"]: answers(a["run_id"]) for a in arms},
            _controls(changed, unchanged, horizon),
            unchanged,
            r["fork_cycle"],
            horizon,
            window,
        )
        if measured.pairs:
            found.append(measured)
        studies.append(
            {
                "run_id": r["run_id"],
                "label": parent["label"] or parent["event_name"],
                "status": r["status"],
                "people": r["agent_count"],
                "cycle": measured.cycle,
                "effects": measured.effects,
            }
        )
    return {
        "studies": studies,
        "together": _together(found) if len(found) > 1 else None,
    }


def _together(found: list[Measured]) -> dict[str, Any]:
    """Judge the people of several studies as one group."""
    effects = []
    for key, (label, _) in METRICS.items():
        parts = [
            (f, e)
            for f in found
            for e in f.effects
            if e["metric"] == key and e["effect"] is not None
        ]
        n = sum(e["n"] for _, e in parts)
        moved = [(e["n"], e["drift"]) for _, e in parts]
        drift = Drift(
            {key: math.hypot(*(size * d for size, d in moved)) / n}
            if n and all(d is not None for _, d in moved)
            else {},
            sum(f.drift.seen for f, _ in parts),
            sum(f.drift.luck for f, _ in parts),
            sum(f.drift.freedom for f, _ in parts),
        )
        gaps = [gap for f, _ in parts for gap in f.gaps[key].values()]
        total = sum(gaps)
        effects.append(
            {
                "metric": key,
                "label": label,
                # Studies that move the same way as everyone together.
                "agree": sum(e["effect"] * total > 0 for _, e in parts),
                **{
                    side: round(sum(e["n"] * e[side] for _, e in parts) / n, 4)
                    if n
                    else None
                    for side in ("changed", "control")
                },
                "drift": round(drift.largest[key], 4) if drift.largest else None,
                "n": n,
                **judge(gaps, drift.largest.get(key), drift),
            }
        )
    return {
        "people": max(e["n"] for e in effects),
        "effects": effects,
        "finding": finding(effects),
    }


def _controls(
    changed: list[dict[str, Any]], unchanged: list[dict[str, Any]], horizon: int
) -> list[tuple[dict, dict]]:
    """Each changed run with the unchanged one that shares its seed."""
    pairs = []
    for arm in changed:
        matches = [
            c
            for c in unchanged
            if c["seed"] == arm["seed"]
            and (c.get("original") is None or c["last_cycle"] >= horizon)
        ] or [c for c in unchanged if c["seed"] == arm["seed"]]
        if matches:
            pairs.append((arm, max(matches, key=lambda c: c["last_cycle"])))
    return pairs


class Measured(NamedTuple):
    """What the pairs of runs that got far enough have to say."""

    cycle: int  # The last cycle all of them finished.
    pairs: list[tuple[dict, dict]]
    unchanged: int  # How many unchanged runs the drift comes from.
    drift: Drift
    gaps: dict[str, dict[str, float]]  # Per measure, each agent's difference.
    effects: list[dict[str, Any]]


def _measure(
    data: dict[str, Answers],
    pairs: list[tuple[dict, dict]],
    unchanged: list[dict[str, Any]],
    fork: int,
    horizon: int,
    window: str,
) -> Measured:
    """How far each measure differs within the pairs since the fork."""
    progress = [min(a["last_cycle"], b["last_cycle"], horizon) for a, b in pairs]
    through = min([p for p in progress if p > fork], default=fork)
    ready = [p for p, last in zip(pairs, progress) if last >= through > fork]
    if not ready:
        return Measured(through, [], 0, Drift({}), {}, [])
    drifting = [a for a in unchanged if a["last_cycle"] >= through]
    after = list(range(fork + 1, through + 1))
    cycles = [through] if window == "last" else after
    drift = _drift(
        data, drifting, [[c] for c in after] if window == "last" else [after]
    )
    gaps: dict[str, dict[str, float]] = {}
    effects = []
    for key, (label, value) in METRICS.items():
        each, tops, bottoms = defaultdict(list), [], []
        for a, b in ready:
            gap, top, bottom = paired(
                data[a["run_id"]], data[b["run_id"]], cycles, value
            )
            for person, size in gap.items():
                each[person].append(size)
            if top is not None:
                tops.append(top)
                bottoms.append(bottom)
        gaps[key] = {person: fmean(sizes) for person, sizes in each.items()}
        effects.append(
            {
                "metric": key,
                "label": label,
                "changed": round(fmean(tops), 4) if tops else None,
                "control": round(fmean(bottoms), 4) if bottoms else None,
                "drift": drift.largest.get(key),
                "n": len(gaps[key]),
                **judge(list(gaps[key].values()), drift.largest.get(key), drift),
            }
        )
    return Measured(through, ready, len(drifting), drift, gaps, effects)


def _drift(
    data: dict[str, Answers], unchanged: list[dict[str, Any]], spans: list[list[int]]
) -> Drift:
    """Compare unchanged runs with each other over every span of cycles."""
    largest: dict[str, float] = {}
    seen = luck = 0.0
    for a, b in combinations(unchanged, 2):
        if a["seed"] == b["seed"]:
            continue
        for key, (_, value) in METRICS.items():
            for cycles in spans:
                gaps = list(
                    paired(data[a["run_id"]], data[b["run_id"]], cycles, value)[
                        0
                    ].values()
                )
                if len(gaps) < 2:
                    continue
                gap = fmean(gaps)
                largest[key] = round(max(largest.get(key, 0), abs(gap)), 4)
                if key != "mood":  # Pool the three shares, which use the same scale.
                    seen += gap * gap
                    luck += variance(gaps) / len(gaps)
    reruns = len({a["seed"] for a in unchanged}) - 1
    # Leaving and trust move together, so each rerun counts as two measurements, not three.
    return Drift(largest, seen, luck, 2 * reruns)


def _curve(
    data: dict[str, Answers],
    arms: list[dict[str, Any]],
    pairs: list[tuple[dict, dict]],
    fork: int,
    through: int,
) -> list[dict[str, Any]]:
    """Each measure by cycle: the shared past, then both timelines and the drift band."""

    def level(run_id: str, cycle: int, value: Callable) -> float | None:
        cells = [
            v
            for rows in data[run_id].values()
            if cycle in rows and (v := value(rows[cycle])) is not None
        ]
        return fmean(cells) if cells else None

    def mean(ids: set[str], cycle: int, value: Callable) -> float | None:
        found = [v for i in ids if (v := level(i, cycle, value)) is not None]
        return round(fmean(found), 4) if found else None

    unchanged = {a["run_id"] for a in arms if a["arm"] == "unchanged"}
    everyone = {a["run_id"] for a in arms}
    curve = []
    for cycle in range(1, through + 1):
        point: dict[str, Any] = {"cycle": cycle, "shared": cycle <= fork}
        for key, (_, value) in METRICS.items():
            if cycle <= fork:
                point[key] = {
                    "control": mean({next(iter(everyone))}, cycle, value)
                    if everyone
                    else None
                }
                continue
            spread = [v for i in unchanged if (v := level(i, cycle, value)) is not None]
            point[key] = {
                "changed": mean({a["run_id"] for a, _ in pairs}, cycle, value),
                "control": mean({b["run_id"] for _, b in pairs}, cycle, value)
                if pairs
                else mean(unchanged, cycle, value),
                "low": round(min(spread), 4) if len(spread) > 1 else None,
                "high": round(max(spread), 4) if len(spread) > 1 else None,
            }
        curve.append(point)
    return curve


def _reached(
    change: dict[str, Any], run_id: str, cycle: int
) -> dict[str, dict[str, Any]] | None:
    """How each agent first learned of the change. None if it wasn't an event."""
    events = change["added"] + change["retold"]
    if not events:
        return None
    heard = analysis.first_heard(run_id, cycle)
    out: dict[str, dict[str, Any]] = {}
    for item in events:
        for agent_id, how in heard.get(item["index"], {}).items():
            if agent_id not in out or how["cycle"] < out[agent_id]["cycle"]:
                out[agent_id] = how
    return out


def _repeatable(
    data: dict[str, Answers],
    changed: dict[str, Any],
    control: dict[str, Any],
    fork: int,
    conditions: bool,
) -> float | None:
    """Whether the model repeats itself: agents given identical input should match."""
    if conditions or changed["model"] != control["model"]:
        return None
    cycle = fork + 1
    inputs: list[dict[str, set]] = []
    for arm in (changed, control):
        seen: dict[str, set] = defaultdict(set)
        for e in db.get_exposures(arm["run_id"], cycle):
            seen[e["agent_id"]].add((e["kind"], e["source_agent_id"], e["content"]))
            if e["kind"] == "broadcast":
                seen[e["agent_id"]].add(arm["schedule"][e["event"]]["event"])
        inputs.append(seen)
    left, right = data[changed["run_id"]], data[control["run_id"]]
    same = [
        left[p][cycle]["action"] == right[p][cycle]["action"]
        for p in left.keys() & right.keys()
        if cycle in left[p]
        and cycle in right[p]
        and inputs[0].get(p) == inputs[1].get(p)
    ]
    return round(fmean(same), 3) if same else None


def _groups(
    agents: dict[str, dict[str, Any]], gaps: dict[str, dict[str, float]]
) -> list[dict[str, Any]]:
    """Average difference by known characteristic, for groups large enough to read."""
    members: dict[tuple[str, str], list[str]] = defaultdict(list)
    for person in gaps["leaving"]:
        agent = agents.get(person)
        if agent:
            for by, value in analysis.characteristics(agent).items():
                members[by, value].append(person)
    out = []
    for (by, value), people in members.items():
        if len(people) < MIN_AGENTS or len(people) == len(gaps["leaving"]):
            continue
        row = {"by": by, "value": value, "n": len(people)}
        for key, sizes in gaps.items():
            found = [sizes[p] for p in people if p in sizes]
            row[key] = round(fmean(found), 4) if found else None
        out.append(row)
    return sorted(out, key=lambda r: (r["by"], -r["n"], r["value"]))


def _people(
    agents: dict[str, dict[str, Any]],
    gaps: dict[str, dict[str, float]],
    heard: dict[str, dict[str, Any]] | None,
    data: dict[str, Answers],
    pair: tuple[dict, dict],
    cycle: int,
) -> list[dict[str, Any]]:
    """Agents ordered by how differently they acted in the two timelines."""
    left, right = data[pair[0]["run_id"]], data[pair[1]["run_id"]]
    out = []
    for person, agent in agents.items():
        if person not in gaps["leaving"]:
            continue
        a, b = left[person].get(cycle), right[person].get(cycle)
        # What they decided in only one of the timelines, and in which.
        flips = {
            key: "changed" if METRICS[key][1](a) else "control"
            for key in ("leaving", "trust_fell", "trust_rose")
            if a and b and METRICS[key][1](a) != METRICS[key][1](b)
        }
        how = (heard or {}).get(person)
        impact = (
            2 * abs(gaps["leaving"][person])
            + abs(gaps["trust_fell"].get(person, 0))
            + abs(gaps["trust_rose"].get(person, 0))
            + abs(gaps["mood"].get(person, 0)) / 2
        )
        out.append(
            {
                "agent_id": person,
                "name": agent["name"],
                "role": agent["role"],
                "region": agent["region"],
                "country": agent.get("country"),
                "impact": round(impact, 3),
                "flips": flips,
                "differs": bool(a and b and a["action"] != b["action"]),
                "heard": how,
            }
        )
    return sorted(out, key=lambda p: (-p["impact"], not p["heard"], p["name"]))


def _reach_summary(people: list[dict[str, Any]], event: bool) -> dict[str, Any] | None:
    """Did agents who heard of the change act differently more often than the rest?"""
    if not event:
        return None
    told = [p for p in people if p["heard"]]
    rest = [p for p in people if not p["heard"]]
    return {
        "reached": len(told),
        "of": len(people),
        "via": {
            via: sum(p["heard"]["via"] == via for p in told)
            for via in ("told", "contact", "news")
        },
        "flipped_reached": sum(bool(p["flips"]) for p in told),
        "flipped_rest": sum(bool(p["flips"]) for p in rest),
    }


def _notes(
    result: dict[str, Any], step: str, unchanged: int, ready: list[tuple[dict, dict]]
) -> list[str]:
    notes = []
    if unchanged < 2:
        notes.append(
            "There is only one unchanged run, so ZELL can't say how much results move by "
            "chance. Add an unchanged rerun to check."
        )
    leaving = result["effects"][0]
    if leaving["changed"] == leaving["control"] == 0:
        notes.append(
            "Nobody left in either timeline, so this event can't show whether the change affects "
            "leaving. One that presses harder would."
        )
    if result["agents"] < 20:
        notes.append(
            f"With {result['agents']} agents, only large differences can be told apart from chance."
        )
    if len(ready) > 1:
        notes.append(
            f"Differences are averaged over {len(ready)} pairs of runs with matching seeds."
        )
    if result["widened"] > 1:
        notes.append(
            f"Unchanged runs differ by more than individual luck explains, so intervals are "
            f"{result['widened']:.1f} times wider."
            + (
                " A second unchanged rerun usually narrows them."
                if unchanged == 2
                else ""
            )
        )
    same = result["repeatable"]
    if same is not None and same < 0.9:
        some = f"Only {analysis.percent(same)} of agents" if same else "No agent"
        notes.append(
            f"{some} who received identical input repeated their answer. "
            "This model server isn't fully repeatable, so expect more drift."
        )
    if result["cycle"] < result["horizon"]:
        notes.append(
            f"These figures stop at {step} {result['cycle']} of {result['horizon']}, "
            "the last one finished in both timelines."
        )
    notes.append(
        "Four measures are tested. One of them can look clear by luck, most of all in small groups."
    )
    return notes


def _matching(arms: list[dict[str, Any]], seed: int) -> dict[str, Any] | None:
    """The unchanged run that shares this seed and got furthest."""
    same = [a for a in arms if a["arm"] == "unchanged" and a["seed"] == seed]
    return max(same, key=lambda a: a["last_cycle"], default=None)


def twin(run: dict[str, Any]) -> str | None:
    """The run in which the people of a changed one live without the change."""
    if run["arm"] != "changed":
        return None
    parent = db.get_simulation_run(run["parent_run_id"])
    found = parent and _matching(arms_of(run, parent), run["seed"])
    return found["run_id"] if found else None


def worlds(run: dict[str, Any], agent_id: str) -> dict[str, Any]:
    """One agent in both timelines, cycle by cycle."""
    parent = db.get_simulation_run(run["parent_run_id"])
    if not parent:
        raise db.NotFound("The run this branch came from is gone.")
    arms = arms_of(run, parent)
    changed = next((a for a in arms if a["run_id"] == run["run_id"]), None)
    if not changed or changed["arm"] != "changed":
        changed = next((a for a in arms if a["arm"] == "changed"), None)
    control = _matching(arms, changed["seed"]) if changed else None
    if not control:
        raise db.NotFound("This branch has no matching unchanged run yet.")
    left, right = (
        {step["cycle"]: step for step in analysis.story(a["run_id"], agent_id)["steps"]}
        for a in (changed, control)
    )
    return {
        "agent_id": agent_id,
        "fork_cycle": run["fork_cycle"],
        "changed_id": changed["run_id"],
        "control_id": control["run_id"],
        "cycles": [
            {
                "cycle": c,
                "shared": c <= run["fork_cycle"],
                "changed": left.get(c),
                "control": right.get(c),
            }
            for c in sorted({*left, *right})
        ],
    }


def beside(
    run: dict[str, Any], people: list[dict[str, Any]], cycle: int
) -> list[dict[str, Any]]:
    """What each of these agents decided in both timelines, and why, in their own words."""
    out = []
    for person in people:
        cycles = worlds(run, person["agent_id"])["cycles"]
        both = next((c for c in cycles if c["cycle"] == cycle), None)
        if not both:
            continue
        # The reason they gave for what sets the timelines apart says more than a passing thought.
        flips = person["flips"]
        why = "thoughts"
        if flips:
            why = "migration_intent" if "leaving" in flips else "trust_shift"
        out.append(
            {k: person[k] for k in ("agent_id", "name", "role", "flips")}
            | {
                k: a and {"state": decided(a), "words": a[why] or a["thoughts"]}
                for k in ("changed", "control")
                for a in [both[k]]
            }
        )
    return out


# ─── Words ───────────────────────────────────────────────────────────────────


def amount(metric: str, value: float | None, signed: bool = False) -> str:
    """A level or difference in the units people read."""
    if value is None:
        return "no data"
    # Halves round away from zero, as they do on screen, so an interval stays symmetrical.
    points = math.floor(abs(value) * 100 + 0.5)
    size = f"{abs(value):.2f}" if metric == "mood" else str(points)
    sign = "" if not float(size) else "−" if value < 0 else "+" if signed else ""
    if metric == "mood":
        return sign + size
    unit = "%" if not signed else " point" if points == 1 else " points"
    return sign + size + unit


def decided(answer: dict[str, Any]) -> str:
    """What an agent decided, such as “Leaving for Lyon · lost trust”."""
    goal = answer["migration_destination"]
    state = f"Leaving for {goal}" if goal else "Leaving"
    if not answer["is_migrating"]:
        state = "Staying"
    if answer["is_less_trusting"]:
        return f"{state} · lost trust"
    return f"{state} · gained trust" if answer["trust_change"] == "increase" else state


def interval_text(effect: dict[str, Any]) -> str:
    """Both ends of an interval, such as “−30 to +12”."""
    if effect["low"] is None:
        return "–"
    ends = (amount(effect["metric"], effect[k], True) for k in ("low", "high"))
    return " to ".join(end.split()[0] for end in ends)


def drift_text(effect: dict[str, Any]) -> str:
    """The largest gap between unchanged runs, or nothing if that wasn't checked."""
    if effect["drift"] is None:
        return ""
    return amount(effect["metric"], effect["drift"], True).lstrip("+").split()[0]


VERDICTS = {
    "clear": "Clear difference",
    "chance": "Could be chance",
    "unchecked": "Not checked against chance",
    "same": "No difference",
    "small": "Too few agents",
    "none": "No answers",
}


def finding(effects: list[dict[str, Any]]) -> str:
    """The result in one sentence, without a full stop."""
    clear = [
        f"{e['label'].lower()} {'rose' if e['effect'] > 0 else 'fell'} by "
        f"{amount(e['metric'], abs(e['effect']), True).lstrip('+')}"
        for e in effects
        if e["verdict"] == "clear"
    ]
    if clear:
        text = " and ".join(filter(None, [", ".join(clear[:-1]), clear[-1]]))
        return text[0].upper() + text[1:]
    verdicts = {e["verdict"] for e in effects}
    if verdicts & {"small", "none"}:
        return "Too few people answered to tell"
    if "unchecked" in verdicts:
        return "The timelines differ, but nothing yet says whether that is chance"
    if "chance" in verdicts:
        return "No difference is larger than chance"
    return "Both timelines came out the same"


def _standing(options: list[dict[str, Any]], rival: str | None) -> str | None:
    """How several options came out, in one sentence without a full stop."""
    rated = [
        (f"“{analysis.brief(o['label'], 60)}”", {e["verdict"] for e in o["effects"]})
        for o in options
        if o["effects"]
    ]
    if not rated:
        return None
    other = f"“{analysis.brief(rival, 60)}”" if rival else "the unchanged run"
    clear = [name for name, verdicts in rated if "clear" in verdicts]
    if len(clear) == 1:
        return f"{clear[0]} differs clearly from {other}"
    if clear:
        return f"{len(clear)} of {len(rated)} options differ clearly from {other}"
    if any("unchecked" in verdicts for _, verdicts in rated):
        return "The options differ, but nothing yet says whether that is chance"
    if len(rated) == 1:
        return f"{rated[0][0]} doesn’t differ from {other} by more than chance"
    return f"No option differs from {other} by more than chance"


def sentence(effect: dict[str, Any]) -> str:
    """One measure with everything needed to judge it."""
    key = effect["metric"]
    text = (
        f"{effect['label']} came to {amount(key, effect['changed'])} with the change and "
        f"{amount(key, effect['control'])} without it, a difference of "
        f"{amount(key, effect['effect'], True)}"
    )
    if effect["low"] is not None:
        text += f" (95% interval {interval_text(effect)})"
    if effect["drift"] is not None:
        text += f", while unchanged runs differ by up to {drift_text(effect)}"
    return f"{text}."
