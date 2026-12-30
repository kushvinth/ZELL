"""The workbench notebook: every question asked of a study, and a report of the answers."""

from __future__ import annotations

import json
from typing import Any

from app.services import talk
from app.services.analysis import brief, percent
from app.services.report import (
    CHANGED,
    CONTROL,
    GREEN,
    INK,
    Chart,
    Heading,
    Interval,
    Intervals,
    Quote,
    Report,
    Table,
    Text,
    beside,
    measures,
)
from app.services.workbench import evidence, summarize
from app.simulation import db
from app.simulation.executor import clean, step_of


def ask(
    run_id: str, question: str, agent_id: str | None, limit: int, model_factory: Any
) -> dict[str, Any]:
    """Answer from the records and keep the finding, with the evidence behind it."""
    data = summarize(
        evidence(run_id, question, agent_id, limit), question, model_factory
    )
    # The run can be renamed later, so it is looked up again whenever this is read.
    kept = {k: v for k, v in data.items() if k not in ("run", "run_id")}
    finding = db.save_finding(run_id, agent_id, question, kept)
    return next(e for e in entries(run_id) if e["key"] == f"ask-{finding}")


def entries(run_id: str | None = None) -> list[dict[str, Any]]:
    """Newest first, for one study or for everything.

    A question put to several agents, or to several timelines, is a single entry.
    """
    runs = {r["run_id"]: r for r in db.list_simulation_runs()}

    def root(run: str | None) -> str | None:
        while run in runs and runs[run]["parent_run_id"] in runs:
            run = runs[run]["parent_run_id"]
        return run

    study = {r for r in runs if root(r) == root(run_id)} if run_id else None
    if run_id and run_id not in runs:
        raise db.NotFound("Run not found.")
    out = []
    for row in db.list_findings():
        if row["run_id"] not in runs or (study and row["run_id"] not in study):
            continue
        out.append(
            {
                "key": f"ask-{row['id']}",
                "kind": "ask",
                "question": row["question"],
                "created_at": row["created_at"],
                "evidence": {
                    **json.loads(row["evidence"]),
                    "run_id": row["run_id"],
                    "run": runs[row["run_id"]],
                },
            }
        )
    talks: dict[tuple, dict[str, Any]] = {}
    for row in db.list_interviews():
        if study and row["run_id"] not in study:
            continue
        same = (row["question"].casefold(), root(row["run_id"]), row["cycle"])
        entry = talks.setdefault(
            same,
            {
                "key": f"interview-{row['id']}",
                "kind": "interview",
                "question": row["question"],
                "cycle": row["cycle"],
                "answers": [],
            },
        )
        entry["answers"].append(row)
        entry["created_at"] = row["created_at"]
    polls: dict[tuple, dict[str, Any]] = {}
    for poll in reversed(db.list_polls()):
        if study and poll["run_id"] not in study:
            continue
        same = (
            poll["question"].casefold(),
            tuple(poll["options"]),
            root(poll["run_id"]),
            poll["cycle"],
        )
        entry = polls.setdefault(
            same,
            {
                "key": f"poll-{poll['id']}",
                "kind": "poll",
                "question": poll["question"],
                "cycle": poll["cycle"],
                "polls": [],
            },
        )
        entry["polls"].append(poll)
        entry["created_at"] = poll["created_at"]
    for entry in polls.values():
        entry["polls"] = [talk.tally(p) for p in entry["polls"]]
        out.append(entry)
    return sorted([*out, *talks.values()], key=lambda e: e["created_at"], reverse=True)


def delete(key: str) -> None:
    entry = next((e for e in entries() if e["key"] == key), None)
    if not entry:
        raise db.NotFound("This finding is no longer in the notebook.")
    if entry["kind"] == "ask":
        db.delete_finding(int(key.removeprefix("ask-")))
    elif entry["kind"] == "interview":
        db.delete_interviews([a["id"] for a in entry["answers"]])
    else:
        for poll in entry["polls"]:
            talk.pollster.stop(poll["id"])
            db.delete_poll(poll["id"])


# ─── As a report ─────────────────────────────────────────────────────────────


def _name(run: dict[str, Any] | None) -> str:
    if not run:
        return "Today's population"
    rerun = " (unchanged rerun)" if run["arm"] == "unchanged" else ""
    return brief(run["label"] or run["event_name"]) + rerun


def _when(run: dict[str, Any] | None, cycle: int | None) -> str:
    return f"{step_of(run)} {cycle}" if cycle else "the start"


def _asked(data: dict[str, Any]) -> list[Any]:
    run, cycles = data["run"], data["cycles"]
    step = _when(run, 1).split()[0]
    who = "one agent" if data["agent_id"] else f"{data['respondents']} agents"
    picked = ", ".join(
        (f"“{p['words']}” " if p["words"] else "") + f"[{p['ref']}]"
        for p in data.get("picked", [])
    )
    blocks: list[Any] = [
        Text(f"{_name(run)}, {data['responses']} answers from {who}.", quiet=True),
        *(
            Text(line)
            for part in data["response"].splitlines()
            if (line := clean(part))
        ),
    ]
    if picked:
        blocks.append(
            Text(f"What answers it best, picked by {data['model']}: {picked}.")
        )
    if both := data.get("comparison"):

        def named(row: dict[str, Any], key: str) -> dict[str, Any]:
            return {**row, key: f"[{row['ref']}] {row[key]}"}

        if both["effects"]:
            blocks += measures([named(e, "label") for e in both["effects"]])
        if both["pairs"]:
            blocks.append(
                beside(
                    [named(p, "name") for p in both["pairs"]],
                    f"The same people in both timelines, in {step} {both['cycle']}.",
                )
            )
    if len(cycles) > 1:
        lines = [
            (name, [(c["cycle"], c[key] / c["responses"]) for c in cycles], colour)
            for name, key, colour in (
                ("Leaving home", "migrating", INK),
                ("Lost trust", "trust_fell", GREEN),
            )
        ]
        blocks.append(
            Chart(f"Share of answers in each {step}.", step.capitalize(), lines)
        )
    if cycles:
        blocks.append(
            Table(
                ["Reference", step.capitalize(), "Answers", "Leaving", "Lost trust"],
                [
                    [
                        f"C{c['cycle']}",
                        str(c["cycle"]),
                        str(c["responses"]),
                        *(
                            f"{c[k]} ({percent(c[k] / c['responses'])})"
                            for k in ("migrating", "trust_fell")
                        ),
                    ]
                    for c in cycles
                ],
                "Every recorded answer in scope, not only the excerpts.",
            )
        )
    if data["changes"]:
        blocks.append(
            Table(
                [
                    step.capitalize(),
                    "Agents",
                    "Decided to leave",
                    "Decided to stay",
                    "Newly lost trust",
                ],
                [
                    [
                        f"{c['cycle'] - 1} to {c['cycle']}",
                        *(
                            str(c[k])
                            for k in ("paired", "entered", "exited", "new_declines")
                        ),
                    ]
                    for c in data["changes"]
                ],
                f"What the same agents did differently from one {step} to the next.",
            )
        )
    for s in data["sources"]:
        place = s["meta"].get("agent_region")
        blocks.append(
            Quote(
                s["snippet"],
                f"[{s['ref']}] {s['meta']['agent_name']}"
                + (f", {place}" if place else "")
                + f", {step} {s['meta']['cycle']}",
            )
        )
    if data["related_edges"]:
        blocks.append(
            Table(
                ["Reference", "From", "To", "Link", step.capitalize()],
                [
                    [
                        e["ref"],
                        e.get("source_name") or e["source"],
                        e.get("target_name") or e["target"],
                        e["relation_type"].replace("_", " "),
                        str(e["cycle"]),
                    ]
                    for e in data["related_edges"]
                ],
                "Recent links between agents.",
            )
        )
    return blocks + [Text(note, quiet=True) for note in data["limitations"]]


def _sides(ids: list[str | None], runs: dict[str, Any]) -> dict[str | None, str]:
    """What to call each timeline a question was put to. The changed one comes first."""

    def changed(run_id: str | None) -> bool:
        return (runs.get(run_id) or {}).get("arm") == "changed"

    order = sorted(dict.fromkeys(ids), key=lambda i: not changed(i))
    if [changed(i) for i in order] == [True, False]:
        return dict(zip(order, ("With the change", "Without it")))
    return {i: _name(runs.get(i)) for i in order}


def _polled(polls: list[dict[str, Any]], runs: dict[str, Any]) -> list[Any]:
    sides = _sides([p["run_id"] for p in polls], runs)
    polls = sorted(polls, key=lambda p: list(sides).index(p["run_id"]))
    first, options = polls[0], polls[0]["options"]
    run = runs.get(first["run_id"])
    short = {"With the change": " with", "Without it": " without"}
    rows = [
        Interval(
            "" if n else option,
            *(100 * p["results"][i][k] for k in ("share", "low", "high")),
            percent(p["results"][i]["share"]) + short.get(sides[p["run_id"]], ""),
            CHANGED
            if (runs.get(p["run_id"]) or {}).get("arm") == "changed"
            else CONTROL
            if len(polls) > 1
            else GREEN,
        )
        for i, option in enumerate(options)
        for n, p in enumerate(polls)
    ]
    blocks: list[Any] = [
        Text(
            f"{_name(run)}, {_when(run, first['cycle']) if run else 'outside any run'}. "
            f"{' and '.join(f'{p["answered"]} of {p["asked"]}' for p in polls)} agents answered. "
            f"Model: {first['model']}.",
            quiet=True,
        ),
        Intervals("How the agents answered, with 95% intervals.", rows),
        Table(
            [
                "Answer",
                *(
                    head
                    for p in polls
                    for head in (
                        sides[p["run_id"]] if len(polls) > 1 else "Agents",
                        "95% interval",
                    )
                ),
            ],
            [
                [
                    option,
                    *(
                        cell
                        for p in polls
                        for r in [p["results"][i]]
                        for cell in (
                            f"{r['count']} ({percent(r['share'])})",
                            f"{percent(r['low'])} to {percent(r['high'])}",
                        )
                    ),
                ]
                for i, option in enumerate(options)
            ],
            "Wilson intervals. Agents saw the answers in random order.",
        ),
    ]
    if len(polls) == 2:
        # The same people were asked in both, so it is possible to say who thinks differently.
        other = {a["agent_id"]: a for a in polls[1]["answers"]}
        both = [
            (a, other[a["agent_id"]])
            for a in first["answers"]
            if a["agent_id"] in other
        ]
        turned = [pair for pair in both if pair[0]["choice"] != pair[1]["choice"]]
        if both:
            blocks.append(
                Text(
                    f"{len(turned)} of the {len(both)} agents who answered in both timelines chose "
                    "differently."
                    if turned
                    else f"All {len(both)} agents who answered in both timelines chose the same."
                )
            )
        if turned:
            return blocks + [
                Table(
                    ["Person", *sides.values()],
                    [
                        [
                            pair[0]["agent_name"],
                            *(
                                f"{options[a['choice']]}. {a['reason'] or ''}".strip()
                                for a in pair
                            ),
                        ]
                        for pair in turned[:8]
                    ],
                    "Some of those who chose differently, and why."
                    if len(turned) > 8
                    else "Everyone who chose differently, and why.",
                )
            ]
    reasons = [a for a in first["answers"] if a["reason"]][:6]
    return blocks + [
        Quote(a["reason"], f"{a['agent_name']}, “{options[a['choice']]}”")
        for a in reasons
    ]


def _interviewed(
    answers: list[dict[str, Any]], cycle: int | None, runs: Any
) -> list[Any]:
    sides = _sides([a["run_id"] for a in answers], runs)
    run = runs.get(next(iter(sides)))
    blocks: list[Any] = [
        Text(
            f"Interviews. {_name(run)}, {_when(run, cycle) if run else 'outside any run'}.",
            quiet=True,
        )
    ]
    people: dict[str, dict[str | None, list[dict[str, Any]]]] = {}
    for a in answers:
        said = people.setdefault(a["agent_id"], {i: [] for i in sides})
        said[a["run_id"]].append(a)
    if len(sides) == 1:
        return blocks + [Quote(a["answer"], a["agent_name"]) for a in answers]
    return blocks + [
        Table(
            ["Person", *sides.values()],
            [
                [
                    next(a["agent_name"] for side in said.values() for a in side),
                    *(
                        " ".join(a["answer"] for a in side) or "–"
                        for side in said.values()
                    ),
                ]
                for said in people.values()
            ],
            "The same people, asked the same question in both timelines.",
        )
    ]


def to_report(found: list[dict[str, Any]]) -> Report:
    runs = {r["run_id"]: r for r in db.list_simulation_runs()}
    blocks: list[Any] = []
    for entry in reversed(found):
        if len(found) > 1:  # A single question is the title already.
            blocks.append(Heading(entry["question"]))
        if entry["kind"] == "ask":
            blocks += _asked(entry["evidence"])
        elif entry["kind"] == "poll":
            blocks += _polled(entry["polls"], runs)
        else:
            blocks += _interviewed(entry["answers"], entry["cycle"], runs)
    if not blocks:
        blocks.append(Text("Nothing has been asked yet."))
    title = found[0]["question"] if len(found) == 1 else "Workbench notebook"
    count = f"{len(found)} finding{'' if len(found) == 1 else 's'}"
    return Report(title, f"{count} from simulated people", blocks)
