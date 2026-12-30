"""Reports and data exports.

One list of blocks describes a report. Markdown, HTML, LaTeX and PDF are renderings
of that list, so every format says the same thing.
"""

from __future__ import annotations

import csv
import html
import io
import json
import math
import re
import threading
import warnings
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from app.services import analysis
from app.simulation import db, study
from app.simulation.executor import DEFAULT_CONDITIONS

CHANGED, CONTROL = "#b24215", "#146c8f"
# Those two always mean with and without the change, so what one run measures has its own.
INK, GREEN = "#1b2127", "#157f67"
# What each is called in LaTeX and in the web page's styles.
INKS = {
    CHANGED: ("changed", "a"),
    CONTROL: ("control", "b"),
    INK: ("ink", "ink"),
    GREEN: ("leaf", "c"),
}


@dataclass
class Heading:
    text: str


@dataclass
class Text:
    text: str
    quiet: bool = False


@dataclass
class Table:
    head: list[str]
    rows: list[list[str]]
    caption: str

    def figures(self) -> list[bool]:
        """Which columns hold only figures, and so line up on the right."""
        return [
            all(re.fullmatch(r"[+−–-]?[\d.,]*%?", cell) for cell in column)
            for column in zip(*self.rows)
        ] or [False] * len(self.head)


@dataclass
class Chart:
    """Shares over time, one line for each series."""

    caption: str
    x: str
    lines: list[tuple[str, list[tuple[int, float]], str]]
    band: list[tuple[int, float, float]] = field(default_factory=list)
    marks: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class Interval:
    name: str
    value: float
    low: float
    high: float
    text: str
    colour: str = CHANGED
    filled: bool = True
    # How far chance alone reaches, to either side of zero.
    drift: float = 0


@dataclass
class Intervals:
    """Percentages, or differences in points, with their intervals."""

    caption: str
    rows: list[Interval]
    difference: bool = False

    def axis(self) -> str:
        return "Difference in points" if self.difference else "Share of agents"

    def names(self) -> tuple[list[str], int]:
        """What to print beside each row, and the length of the longest."""
        names = [analysis.brief(r.name, 26) for r in self.rows]
        return names, max(map(len, names))

    def tick(self, value: int) -> str:
        if self.difference:
            return f"{value:+d}".replace("-", "−") if value else "0"
        return f"{value}%"


@dataclass
class Quote:
    text: str
    source: str


Block = Heading | Text | Table | Chart | Intervals | Quote


@dataclass
class Report:
    title: str
    subtitle: str
    blocks: list[Block]
    summary: str = ""
    date: str = field(
        default_factory=lambda: f"{datetime.now().day} {datetime.now():%B %Y}"
    )


# ─── Content ─────────────────────────────────────────────────────────────────


def _percent(count: float, total: float) -> str:
    return analysis.percent(count / total) if total else "–"


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def _summary(
    run: dict[str, Any],
    points: list[dict[str, Any]],
    result: dict[str, Any] | None,
    tried: dict[str, Any] | None,
    again: dict[str, Any] | None,
    step: str,
) -> str:
    n = run["agent_count"]
    out = [
        f"{n} simulated {'person' if n == 1 else 'people'} lived through "
        f"{_count(len(points), step)} of {run['year']}"
        + (f", played by {run['model']}." if run["model"] else ".")
    ]
    if result:
        out += [
            f"After {step} {result['fork_cycle']} their history was split in two."
            if result["fork_cycle"]
            else "Their history was split in two from the start.",
            *study.changes(result["change"], step),
            f"{result['finding']}.",
        ]
        shares = [e for e in result["effects"] if e["effect"] is not None]
        lead = [e for e in shares if e["verdict"] == "clear"] or sorted(
            (e for e in shares if e["metric"] != "mood"),
            key=lambda e: -abs(e["effect"]),
        )
        if lead and lead[0]["effect"]:
            out.append(study.sentence(lead[0]))
        if again:
            out.append("The study was repeated with other people. " + _everyone(again))
        return " ".join(out)
    last = points[-1]

    def both(p: dict[str, Any]) -> list[str]:
        return [
            _percent(p[k], p["agent_count"])
            for k in ("migrating_count", "less_trusting_count")
        ]

    leaving, distrust = both(last)
    text = (
        f"In {step} {last['cycle']}, {leaving} were leaving home and {distrust} "
        "trusted someone less"
    )
    if len(points) > 1:
        text += ", from {} and {} in {} {}".format(
            *both(points[0]), step, points[0]["cycle"]
        )
    out.append(f"{text}.")
    if last["mood"] is not None:
        out.append(
            f"Mood averaged {study.amount('mood', last['mood'])}, where 0 is an ordinary "
            f"{step} and −2 much worse."
        )
    if feeling := next(iter(last["emotion_breakdown"]), None):
        out.append(f"The most common feeling was {feeling}.")
    if tried:
        one = len(tried["options"]) == 1
        options = _count(len(tried["options"]), "option")
        out.append(f"{options} {'was' if one else 'were'} then tried.")
        out.append(f"{tried['finding']}.")
    return " ".join(out)


def _by_cycle(points: list[dict[str, Any]], step: str) -> Table:
    return Table(
        [
            step.capitalize(),
            "Answers",
            "Leaving",
            "Lost trust",
            "Gained trust",
            "Mood",
            "Most common feeling",
        ],
        [
            [
                str(p["cycle"]),
                str(p["agent_count"]),
                _percent(p["migrating_count"], p["agent_count"]),
                _percent(p["less_trusting_count"], p["agent_count"]),
                _percent(p["more_trusting_count"], p["agent_count"]),
                study.amount("mood", p["mood"]) if p["mood"] is not None else "–",
                next(iter(p["emotion_breakdown"]), "–"),
            ]
            for p in points
        ],
        "Share of the agents who answered. Mood runs from −2, much worse than usual, to 2, much better.",
    )


def measures(effects: list[dict[str, Any]]) -> list[Block]:
    """What a change did to every measure, as a figure and as a table."""
    amount, blocks = study.amount, []
    measured = [e for e in effects if e["effect"] is not None and e["low"] is not None]
    if shares := [e for e in measured if e["metric"] != "mood"]:
        blocks.append(
            Intervals(
                "Difference made by the change, with 95% intervals. Shading covers the gaps seen between "
                "unchanged runs. A filled dot is a clear difference, a hollow one could be chance.",
                [
                    Interval(
                        e["label"],
                        *(100 * e[k] for k in ("effect", "low", "high")),
                        amount(e["metric"], e["effect"], True),
                        filled=e["verdict"] == "clear",
                        drift=100 * (e["drift"] or 0),
                    )
                    for e in shares
                ],
                difference=True,
            )
        )
    blocks.append(
        Table(
            [
                "Measure",
                "With",
                "Without",
                "Difference",
                "95% interval",
                "Drift",
                "Verdict",
            ],
            [
                [
                    e["label"],
                    amount(e["metric"], e["changed"]),
                    amount(e["metric"], e["control"]),
                    amount(e["metric"], e["effect"], True),
                    study.interval_text(e),
                    study.drift_text(e) or "–",
                    study.VERDICTS[e["verdict"]],
                ]
                for e in effects
            ],
            "Each measure with and without the change. Drift is the largest gap between two unchanged runs. A "
            "difference is clear only when it is larger than the drift and its interval leaves out zero.",
        )
    )
    return blocks


def _comparison(result: dict[str, Any], step: str) -> list[Block]:
    fork = f"{step} {result['fork_cycle']}" if result["fork_cycle"] else "the start"
    blocks: list[Block] = [
        Heading("What the change did"),
        Text(
            f"Both timelines share every memory up to {fork}. {' '.join(study.changes(result['change'], step))} "
            f"The figures below compare the same {result['agents']} agents with and without the change in "
            f"{step} {result['cycle']}."
        ),
        *measures(result["effects"]),
    ]
    for key, label in (("leaving", "Leaving home"), ("trust_fell", "Lost trust")):
        curve = result["curve"]
        line = [
            (p["cycle"], p[key]["control"])
            for p in curve
            if p[key]["control"] is not None
        ]
        joint = [(c, v) for c, v in line if c == result["fork_cycle"]]
        changed = [
            (p["cycle"], p[key]["changed"])
            for p in curve
            if not p["shared"] and p[key]["changed"] is not None
        ]
        band = [
            (p["cycle"], p[key]["low"], p[key]["high"])
            for p in curve
            if not p["shared"] and p[key]["low"] is not None
        ]
        blocks.append(
            Chart(
                f"{label} in both timelines."
                + (" The band spans every unchanged run." if len(band) > 1 else ""),
                step.capitalize(),
                [
                    ("Without", line, CONTROL),
                    ("With the change", joint + changed, CHANGED),
                ],
                band,
                [(result["fork_cycle"], "Split")] if result["fork_cycle"] else [],
            )
        )
    if reach := result["reach"]:
        rest = reach["of"] - reach["reached"]
        text = (
            f"{reach['reached']} of {reach['of']} agents heard about it: {reach['via']['told']} "
            f"directly, {reach['via']['contact']} from someone they know and "
            f"{reach['via']['news']} from the news. Of those who heard, {reach['flipped_reached']} "
            "decided differently about leaving or trust"
        )
        blocks.append(
            Text(
                f"{text}, against {reach['flipped_rest']} of the {rest} who never did."
                if rest
                else f"{text}."
            )
        )
    return blocks + [Text(note, quiet=True) for note in result["notes"]]


def _side_by_side(
    head: list[str], rows: list[tuple[list[str], list[dict[str, Any]]]], made: str
) -> list[Block]:
    """The effects of several branches: two figures, then every measure in a table.

    Each row starts with the cells that name it.
    """
    blocks: list[Block] = []
    for key, caption in (
        (
            "leaving",
            f"Leaving home: the difference {made}, with 95% intervals. Shading covers the gaps seen "
            "between unchanged runs. A filled dot is a clear difference, a hollow one could be chance.",
        ),
        ("trust_fell", "Lost trust, drawn the same way."),
    ):
        drawn = [
            Interval(
                cells[0],
                *(100 * e[k] for k in ("effect", "low", "high")),
                study.amount(key, e["effect"], True),
                filled=e["verdict"] == "clear",
                drift=100 * (e["drift"] or 0),
            )
            for cells, effects in rows
            for e in effects
            if e["metric"] == key and e["low"] is not None
        ]
        if drawn:
            blocks.append(Intervals(caption, drawn, difference=True))

    def cell(e: dict[str, Any]) -> str:
        text = study.amount(e["metric"], e["effect"], True).split()[0]
        if e["low"] is not None:
            text += f" ({study.interval_text(e)})"
        return text + (" *" if e["verdict"] == "clear" else "")

    return [
        *blocks,
        Table(
            [*head, *(label for label, _ in study.METRICS.values())],
            [[*cells, *map(cell, effects)] for cells, effects in rows],
            "Differences from the unchanged run, in points or steps of mood, with 95% intervals. An asterisk "
            "marks a clear difference.",
        ),
    ]


def _tried(tried: dict[str, Any], step: str) -> list[Block]:
    """Every branch of a run side by side, for the report of the run itself."""
    rows = [([o["label"]], o["effects"]) for o in tried["options"]]
    return [
        Heading("What was tried"),
        Text(
            f"{tried['finding']}. Each option branched off this run and is measured against an unchanged run "
            f"of the same people, at its last finished {step}. Its own report has the details."
        ),
        *_side_by_side(["Option"], rows, "each option makes"),
        Text(
            f"{len(rows) * len(study.METRICS)} differences are tested here, so one may look clear by luck.",
            quiet=True,
        ),
    ]


def _everyone(again: dict[str, Any]) -> str:
    both = again["together"]
    lead = next(
        (e for e in both["effects"] if e["verdict"] == "clear"), both["effects"][0]
    )
    text = f"Over all {both['people']} people, {both['finding'][:1].lower() + both['finding'][1:]}."
    if lead["effect"]:
        text += (
            f" {lead['agree']} of {len(again['studies'])} studies {'points' if lead['agree'] == 1 else 'point'} "
            f"the same way on {lead['label'].lower()}."
        )
    return text


def _repeated(again: dict[str, Any]) -> list[Block]:
    """The same change among other people, study by study and all of them at once."""
    both = again["together"]
    rows = [
        ([s["label"], str(s["people"])], s["effects"])
        for s in (*again["studies"], {**both, "label": "Everyone together"})
    ]
    return [
        Heading("With other people"),
        Text(
            "The study was repeated with new groups that have the same mix of countries, ages and occupations. "
            "Nobody takes part in two of them, so their differences can also be judged as one large group. "
            + _everyone(again)
        ),
        *_side_by_side(["Study", "People"], rows, "the change makes in each study"),
    ]


def beside(people: list[dict[str, Any]], caption: str) -> Table:
    """The same agents in both timelines: what they decided, and what they thought."""

    def told(side: dict[str, str] | None) -> str:
        return f"{side['state']}. “{side['words']}”" if side else "–"

    return Table(
        ["Person", "Without the change", "With the change"],
        [
            [
                ", ".join(filter(None, (p["name"], p["role"]))),
                told(p["control"]),
                told(p["changed"]),
            ]
            for p in people
        ],
        caption,
    )


def _twins(run: dict[str, Any], result: dict[str, Any], step: str) -> list[Block]:
    """The agents the change moved most."""
    moved = [p for p in result["people"] if p["flips"]][:4]
    if not moved:
        return []
    return [
        Heading("The same people in both timelines"),
        beside(
            study.beside(run, moved, result["cycle"]),
            f"The agents whose decisions moved most, in {step} {result['cycle']}.",
        ),
    ]


def _voices(rows: list[dict[str, Any]], step: str) -> list[Block]:
    """A few answers from each side, picked by record order rather than by taste."""
    blocks: list[Block] = []
    seen: set[str] = set()
    for title, test in (
        ("Leaving", lambda r: r["is_migrating"]),
        ("Losing trust", lambda r: r["is_less_trusting"] and not r["is_migrating"]),
        ("Staying put", lambda r: not r["is_migrating"] and not r["is_less_trusting"]),
    ):
        picks = [r for r in reversed(rows) if test(r) and r["agent_id"] not in seen][:2]
        for r in picks:
            seen.add(r["agent_id"])
            blocks.append(
                Quote(
                    r["said"] or r["action"] or r["thoughts"],
                    f"{r['agent_name']}, {r['agent_role']}, {r['agent_region']}. "
                    f"{title}, {step} {r['cycle']}. Record {r['id']}.",
                )
            )
    return [Heading("In their own words"), *blocks] if blocks else []


def _travelled(run_id: str, step: str) -> list[Block]:
    events = analysis.spread(run_id)["events"]
    blocks: list[Block] = [
        Heading("How the news travelled"),
        Table(
            ["Event", "Reached", "Told", "Word of mouth", "News"],
            [
                [
                    e["event"],
                    f"{e['reached']} of {e['of']}",
                    *(
                        str(sum(c[via] for c in e["curve"]))
                        for via in ("told", "contact", "news")
                    ),
                ]
                for e in events
            ],
            "How each agent first learned of each event.",
        ),
    ]
    if chain := max((e["chain"] for e in events), key=len, default=[]):
        blocks.append(
            Table(
                ["Person", step.capitalize(), "What they were told"],
                [
                    [
                        c["name"],
                        str(c.get("cycle", "–")),
                        c.get("words") or "The original announcement",
                    ]
                    for c in chain
                ],
                "The longest chain of retellings.",
            )
        )
    return blocks


def _settings(run: dict[str, Any], step: str) -> list[Block]:
    facts = [
        ["Agents", str(run["agent_count"])],
        ["Length", _count(run["cycles"], step)],
        ["Year", str(run["year"])],
        ["Status", run["status"]],
    ]
    if run["model"]:
        facts.append(["Model", run["model"]])
    if run["temperature"] is not None:
        facts.append(["Model temperature", str(run["temperature"])])
    if run["seed"] is not None:
        facts.append(["Seed", str(run["seed"])])
    if run["conditions"]:
        conditions = {**DEFAULT_CONDITIONS, **run["conditions"]}
        facts.append(["News", conditions["news"]])
        facts.append(["Word of mouth", study.setting("", conditions["contacts"])])
        facts += [
            [name.capitalize(), study.setting(name, conditions[name])]
            for name in ("temperature", "wind", "rain", "conflict")
            if name in conditions
        ]
    facts.append(["Run ID", run["run_id"]])
    return [
        Heading("Settings"),
        Table(["Setting", "Value"], facts, "Everything needed to run this again."),
    ]


def build(run_id: str) -> Report:
    run = db.get_simulation_run(run_id)
    if not run:
        raise db.NotFound("Run not found.")
    points = db.get_run_evolution(run_id)
    rows = db.get_answers(run_id)
    step = {**DEFAULT_CONDITIONS, **run["conditions"]}["step"]
    step = step if run["conditions"] else "cycle"
    result = study.compare(run) if run["parent_run_id"] and points else None
    result = result if result and result["effects"] else None
    again = study.repeats(run) if result else None
    again = again if again and again["together"] else None
    if again:
        again["studies"] = [s for s in again["studies"] if s["effects"]]
    tried = study.options(run)
    tried["options"] = [o for o in tried["options"] if o["effects"]]
    tried = tried if tried["options"] else None
    notes = [Text(line) for line in (run["notes"] or "").splitlines() if line.strip()]
    blocks: list[Block] = [Heading("Notes"), *notes] if notes else []
    blocks += [
        Heading("The scenario"),
        Table(
            [step.capitalize(), "Event", "Told first"],
            [
                [
                    str(e["cycle"]),
                    e["event"],
                    study.told(e.get("audience")).capitalize(),
                ]
                for e in run["schedule"]
            ],
            "What happens, and who hears it directly.",
        ),
    ]
    if result:
        blocks += _comparison(result, step)
        blocks += _repeated(again) if again else []
        blocks += _twins(run, result, step)
    if tried:
        blocks += _tried(tried, step)
    if points:
        blocks += [
            Heading(f"{step.capitalize()} by {step}"),
            _by_cycle(points, step),
        ]
        # A comparison has already drawn these lines.
        if not result and len(points) > 1:
            blocks.append(
                Chart(
                    "Share of agents leaving home and losing trust.",
                    step.capitalize(),
                    [
                        (
                            name,
                            [(p["cycle"], p[key] / p["agent_count"]) for p in points],
                            colour,
                        )
                        for name, key, colour in (
                            ("Leaving", "migrating_count", INK),
                            ("Lost trust", "less_trusting_count", GREEN),
                        )
                    ],
                )
            )
        goals = Counter(
            r["migration_destination"]
            for r in rows
            if r["cycle"] == points[-1]["cycle"]
            and r["is_migrating"]
            and r["migration_destination"]
        )
        if goals:
            blocks.append(
                Table(
                    ["Destination", "Agents"],
                    [[place, str(n)] for place, n in goals.most_common(10)],
                    f"Where those leaving say they will go, {step} {points[-1]['cycle']}.",
                )
            )
        if db.checkpoint_cycles(run_id):
            blocks += _travelled(run_id, step)
    blocks += _voices(rows, step)
    if checks := analysis.health(run_id)["checks"]:
        blocks += [
            Heading("Checks"),
            Table(
                ["Check", "Result", "Finding"],
                [
                    [
                        c["label"],
                        "Fine" if c["ok"] else "Look closer",
                        c["text"] + ("" if c["ok"] else f" {c['fix']}"),
                    ]
                    for c in checks
                ],
                "The usual ways simulated groups go wrong.",
            ),
        ]
    blocks.append(Heading("How to read this"))
    if result or tried:
        blocks.append(
            Text(
                "Both timelines start from the same saved moment and share a random seed, so each agent is "
                "compared with itself. Intervals are 95% Student-t intervals of those paired differences, "
                "widened when unchanged runs drift apart by more than individual luck explains."
            )
        )
    blocks += [
        Text(
            "Agents are played by a language model. Their answers show how this model plays these people, not "
            "what real people would do. Use them to find questions and explanations to test elsewhere."
        ),
        Text(
            "Character and personal circumstances were assigned at random, never inferred from country or "
            "occupation. Every figure counts recorded answers. No figure was written by the model."
        ),
        *_settings(run, step),
    ]
    return Report(
        run["label"] or run["event_name"],
        f"{_count(run['agent_count'], 'agent')}, {len(points)} of {_count(run['cycles'], step)}, {run['year']}",
        blocks,
        _summary(run, points, result, tried, again, step) if points else "",
    )


def _numbered(blocks: list[Block]) -> Iterator[tuple[Block, str]]:
    """Each block with the number its caption carries."""
    seen: Counter[str] = Counter()
    for b in blocks:
        kind = {Table: "Table", Chart: "Figure", Intervals: "Figure"}.get(type(b), "")
        seen[kind] += 1
        yield b, f"{kind} {seen[kind]}." if kind else ""


# ─── Markdown ────────────────────────────────────────────────────────────────


def to_markdown(report: Report) -> str:
    def cell(text: str) -> str:
        return re.sub(r"\s+", " ", text).replace("|", "\\|")

    out = [f"# {report.title}", f"{report.subtitle}. {report.date}.", report.summary]
    for b, label in _numbered(report.blocks):
        if isinstance(b, Heading):
            out.append(f"## {b.text}")
        elif isinstance(b, Text):
            out.append(b.text)
        elif isinstance(b, Quote):
            out.append(f"> {b.text}\n>\n> {b.source}")
        elif isinstance(b, Table):
            rule = ["---:" if right else "---" for right in b.figures()]
            table = "\n".join(
                "| " + " | ".join(map(cell, row)) + " |"
                for row in (b.head, rule, *b.rows)
            )
            out += [f"{label} {b.caption}", table]
    return "\n\n".join(filter(None, out)) + "\n"


# ─── Charts ──────────────────────────────────────────────────────────────────


def _scale(chart: Chart) -> tuple[float, float]:
    """The top of the axis and the step between ticks that suit the data."""
    values = [v for _, line, _ in chart.lines for _, v in line]
    values += [v for _, low, high in chart.band for v in (low, high)]
    top = max(values, default=1) or 0.1
    step = next(s for s in (0.02, 0.05, 0.1, 0.2, 0.25) if top / s <= 5)
    return min(1.0, math.ceil(top / step - 1e-9) * step), step


def _range(chart: Intervals) -> tuple[int, int, int]:
    """Both ends of the axis and the step between ticks, in points."""
    low = min(0, *(min(r.low, -r.drift) for r in chart.rows))
    high = max(0, *(max(r.high, r.drift) for r in chart.rows))
    step = next(s for s in (1, 2, 5, 10, 20, 25, 50) if (high - low) / s <= 7)
    return math.floor(low / step) * step, math.ceil(high / step) * step, step


def _cycles(chart: Chart) -> list[int]:
    return sorted({c for _, line, _ in chart.lines for c, _ in line})


def _ticks(chart: Chart) -> list[int]:
    cycles = _cycles(chart)
    return cycles[:: max(1, math.ceil(len(cycles) / 12))]


def _apart(ends: list[float], gap: float) -> list[float]:
    """Move labels that would touch away from each other, keeping their order."""
    out = list(ends)
    order = sorted(range(len(ends)), key=lambda i: ends[i])
    for a, b in zip(order, order[1:]):
        if (short := gap - (out[b] - out[a])) > 0:
            out[a] -= short / 2
            out[b] += short / 2
    return out


# ─── HTML ────────────────────────────────────────────────────────────────────

CSS = """
:root{color-scheme:light dark;--ink:#1b2127;--quiet:#56626d;--line:#d9dfe4;--paper:#fff;--a:#b24215;--b:#146c8f;--c:#157f67}
@media(prefers-color-scheme:dark){:root{--ink:#eceff1;--quiet:#a9b4bd;--line:#333b41;--paper:#16191c;--a:#fa965f;--b:#6fc5e0;--c:#4fc3a6}}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:46rem;margin:0 auto;padding:3rem 1.25rem 5rem;overflow-wrap:anywhere}h1{font-size:1.9rem;line-height:1.25;font-weight:600;margin:0 0 .4rem;text-wrap:balance}
h2{font-size:1.2rem;font-weight:600;margin:3rem 0 .8rem}p{margin:.8rem 0}.quiet,figcaption,cite{color:var(--quiet);font-size:.875rem;font-style:normal}
.lead{font:1.15rem/1.65 Newsreader,"Iowan Old Style",Palatino,Georgia,serif;margin:1.6rem 0;padding:1.2rem 0;border-block:1px solid var(--line)}
figure{margin:1.6rem 0}.wide{overflow-x:auto}table{overflow-wrap:break-word;border-collapse:collapse;width:100%;font-size:.9rem;border-block:1.5px solid var(--ink);margin-top:.5rem}
th{text-align:left;font-weight:600;border-bottom:1px solid var(--ink)}th,td{padding:.4rem 1rem .4rem 0;vertical-align:top}th:last-child,td:last-child{padding-right:0}
td{border-bottom:1px solid var(--line)}tr:last-child td{border-bottom:0}.n{text-align:right;white-space:nowrap}figcaption b{color:var(--ink);font-weight:600}
blockquote{margin:1.3rem 0;padding:0 0 0 1.5rem}blockquote p{font:1.1rem/1.55 Newsreader,"Iowan Old Style",Palatino,Georgia,serif;margin:0 0 .2rem}
svg{width:100%;height:auto;display:block;margin-bottom:.5rem}svg text{fill:var(--quiet);font-size:11px}svg .t{fill:var(--ink)}
@media(max-width:600px){svg text{font-size:17px}td{min-width:4rem}}
@media print{body{font-size:10.5pt}main{padding:0;max-width:none}figure,blockquote,tr{break-inside:avoid}h2{break-after:avoid}}
"""


def _svg(chart: Chart) -> str:
    high, step = _scale(chart)
    cycles = _cycles(chart)
    if not cycles:
        return ""
    w, h, left, right, top, bottom = 640, 260, 54, 150, 12, 44
    span = max(cycles[-1] - cycles[0], 1)

    def x(c: float) -> float:
        return round(left + (w - left - right) * (c - cycles[0]) / span, 1)

    def y(v: float) -> float:
        return round(h - bottom - (h - top - bottom) * v / high, 1)

    out = [
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(chart.caption)}">'
    ]
    for i in range(round(high / step) + 1):
        v = i * step
        out.append(
            f'<line x1="{left}" x2="{w - right}" y1="{y(v)}" y2="{y(v)}" stroke="var(--line)"/>'
            f'<text x="{left - 8}" y="{y(v) + 4}" text-anchor="end">{v:.0%}</text>'
        )
    out += [
        f'<text x="{x(c)}" y="{h - bottom + 18}" text-anchor="middle">{c}</text>'
        for c in _ticks(chart)
    ]
    out.append(
        f'<text x="{(left + w - right) / 2}" y="{h - 6}" text-anchor="middle">{html.escape(chart.x)}</text>'
    )
    for c, label in chart.marks:
        if c in cycles:
            out.append(
                f'<line x1="{x(c)}" x2="{x(c)}" y1="{top}" y2="{h - bottom}" stroke="var(--quiet)" stroke-dasharray="3 4"/>'
                f'<text x="{x(c) + 6}" y="{top + 10}">{html.escape(label)}</text>'
            )
    if len(chart.band) > 1:
        edge = [f"{x(c)},{y(b)}" for c, _, b in chart.band]
        edge += [f"{x(c)},{y(a)}" for c, a, _ in reversed(chart.band)]
        out.append(
            f'<polygon points="{" ".join(edge)}" fill="var(--b)" opacity=".16"/>'
        )
    lines = [line for line in chart.lines if line[1]]
    for name, line, colour in lines:
        ink = f"var(--{INKS[colour][1]})"
        points = " ".join(f"{x(c)},{y(v)}" for c, v in line)
        out.append(
            f'<polyline points="{points}" fill="none" stroke="{ink}" stroke-width="2" stroke-linejoin="round"/>'
        )
        out += [
            f'<circle cx="{x(c)}" cy="{y(v)}" r="4" fill="{ink}" stroke="var(--paper)" stroke-width="1.5"/>'
            for c, v in line
        ]
    ends = _apart([y(line[-1][1]) for _, line, _ in lines], 19)
    for (name, line, _), at in zip(lines, ends):
        out.append(
            f'<text class="t" x="{x(line[-1][0]) + 12}" y="{at + 4:.1f}">{html.escape(name)}</text>'
        )
    return "".join(out) + "</svg>"


def _svg_intervals(chart: Intervals) -> str:
    low, high, step = _range(chart)
    names, longest = chart.names()
    w, left, right, row = 640, 14 + 10 * longest, 122, 34
    h = row * len(chart.rows) + 44

    def x(v: float) -> float:
        return round(left + (w - left - right) * (v - low) / (high - low), 1)

    out = [
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(chart.caption)}">'
    ]
    for v in range(low, high + 1, step):
        out.append(
            f'<line x1="{x(v)}" x2="{x(v)}" y1="0" y2="{h - 40}" stroke="var(--{"quiet" if v == 0 else "line"})"/>'
            f'<text x="{x(v)}" y="{h - 24}" text-anchor="middle">{chart.tick(v)}</text>'
        )
    out.append(
        f'<text x="{(left + w - right) / 2}" y="{h - 4}" text-anchor="middle">{chart.axis()}</text>'
    )
    for i, (r, name) in enumerate(zip(chart.rows, names)):
        y = row * (i + 0.5)
        ink = f"var(--{INKS[r.colour][1]})"
        if r.drift:
            out.append(
                f'<rect x="{x(-r.drift)}" y="{y - 11}" width="{x(r.drift) - x(-r.drift):.1f}" height="22" fill="var(--b)" opacity=".16"/>'
            )
        out.append(
            f'<line x1="{x(r.low)}" x2="{x(r.high)}" y1="{y}" y2="{y}" stroke="{ink}" stroke-width="2" stroke-linecap="round"/>'
            f'<circle cx="{x(r.value)}" cy="{y}" r="5.5" fill="{ink if r.filled else "var(--paper)"}" stroke="{ink}" stroke-width="2"/>'
            f'<text class="t" x="{left - 14}" y="{y + 4}" text-anchor="end">{html.escape(name)}</text>'
            f'<text class="t" x="{w - right + 14}" y="{y + 4}">{html.escape(r.text)}</text>'
        )
    return "".join(out) + "</svg>"


def to_html(report: Report) -> str:
    e = html.escape
    out = [
        f"<h1>{e(report.title)}</h1><p class=quiet>{e(report.subtitle)}. {report.date}.</p>"
    ]
    if report.summary:
        out.append(f"<p class=lead>{e(report.summary)}</p>")
    for b, label in _numbered(report.blocks):
        if isinstance(b, Heading):
            out.append(f"<h2>{e(b.text)}</h2>")
        elif isinstance(b, Text):
            out.append(f"<p{' class=quiet' if b.quiet else ''}>{e(b.text)}</p>")
        elif isinstance(b, Quote):
            out.append(
                f"<blockquote><p>{e(b.text)}</p><cite>{e(b.source)}</cite></blockquote>"
            )
        else:
            caption = f"<figcaption><b>{label}</b> {e(b.caption)}</figcaption>"
            if isinstance(b, Table):
                kinds = [" class=n" if right else "" for right in b.figures()]
                head, *body = (
                    "<tr>"
                    + "".join(
                        f"<{tag}{kind}>{e(c)}</{tag}>" for c, kind in zip(row, kinds)
                    )
                    + "</tr>"
                    for tag, row in [("th", b.head), *(("td", r) for r in b.rows)]
                )
                out.append(
                    f"<figure>{caption}<div class=wide><table><thead>{head}</thead>"
                    f"<tbody>{''.join(body)}</tbody></table></div></figure>"
                )
            else:
                drawn = _svg(b) if isinstance(b, Chart) else _svg_intervals(b)
                out.append(f"<figure>{drawn}{caption}</figure>")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{e(report.title)} · ZELL</title><style>{CSS}</style></head><body><main>{''.join(out)}"
        "<p class=quiet>Made with ZELL</p></main></body></html>"
    )


# ─── LaTeX ───────────────────────────────────────────────────────────────────

_TEX = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "%": r"\%",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "−": r"$-$",
    "–": "--",
    "→": r"$\rightarrow$",
    "“": "``",
    "”": "''",
    "‘": "`",
    "’": "'",
    "°": r"\textdegree{}",
    # After the end of a table row, these two would be read as options of \\.
    "[": "{[}",
    "*": "{*}",
}


def tex(text: str) -> str:
    """Escape text for LaTeX in one pass, so replacements are never escaped again."""
    text = "".join(ch for ch in re.sub(r"\s+", " ", str(text)) if ch.isprintable())
    return "".join(_TEX.get(ch, ch) for ch in text)


PREAMBLE = r"""% Made with ZELL. Compile with XeLaTeX, LuaLaTeX or Tectonic.
\documentclass[11pt,a4paper]{article}
\usepackage{fontspec}
% For names or answers in Chinese, Hindi or Arabic, choose a font that has them:
% \setmainfont{Noto Serif CJK SC}
\usepackage{textcomp,microtype}
\usepackage[margin=2.5cm]{geometry}
\usepackage{array,booktabs,longtable,ragged2e,xcolor,caption,float}
\usepackage{pgfplots}
\usepgfplotslibrary{fillbetween}
\pgfplotsset{compat=1.17,every axis/.append style={axis line style={draw=none},tick style={draw=none},
  tick label style={font=\footnotesize,text=quiet},label style={font=\footnotesize,text=quiet},clip=false}}
\usepackage[hidelinks]{hyperref}
\definecolor{changed}{HTML}{B24215}
\definecolor{control}{HTML}{146C8F}
\definecolor{ink}{HTML}{1B2127}
\definecolor{leaf}{HTML}{157F67}
\definecolor{quiet}{HTML}{56626D}
\captionsetup{font=small,labelfont=bf,labelsep=period,skip=6pt}
\captionsetup[figure]{skip=2pt}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0.6em}
\renewcommand{\arraystretch}{1.2}
\newcolumntype{L}[1]{>{\RaggedRight\arraybackslash}p{#1}}
% Starts a new page when little is left, so no heading ends one on its own.
\newcommand{\room}{\par\ifdim\dimexpr\pagegoal-\pagetotal\relax<14\baselineskip\newpage\fi}
"""


def _tex_table(b: Table) -> str:
    # Latin Modern runs a good tenth wider than the face these widths are measured in.
    room, size = 6.3, 11.4
    needed, widths = _columns(b, size, room, 0.17)
    spec = "".join(
        ("r" if right else "l")
        if width >= need
        else rf"L{{{width / room:.3f}\linewidth}}"
        for right, need, width in zip(b.figures(), needed, widths)
    )
    head = " & ".join(rf"\textbf{{{tex(h)}}}" for h in b.head) + r" \\"
    rows = "\n".join(" & ".join(map(tex, r)) + r" \\" for r in b.rows)
    return rf"""{{\small
\begin{{longtable}}{{@{{}}{spec}@{{}}}}
\caption{{{tex(b.caption)}}}\\
\toprule
{head}
\midrule
\endfirsthead
\toprule
{head}
\midrule
\endhead
\bottomrule
\endlastfoot
{rows}
\end{{longtable}}}}"""


def _tex_figure(axis: str, body: list[str], caption: str) -> str:
    return "\n".join(
        [
            # Floating figures and longtable can push each other off a page, so these stay put.
            r"\begin{figure}[H]\centering",
            rf"\begin{{tikzpicture}}\begin{{axis}}[{axis}]",
            *body,
            r"\end{axis}\end{tikzpicture}",
            rf"\caption{{{tex(caption)}}}\end{{figure}}",
        ]
    )


def _tex_chart(b: Chart) -> str:
    high, step = _scale(b)
    body = []
    if len(b.band) > 1:
        for name, at in (("low", 1), ("high", 2)):
            points = " ".join(f"({p[0]},{p[at] * 100:g})" for p in b.band)
            body.append(
                rf"\addplot[name path={name},draw=none,forget plot] coordinates {{{points}}};"
            )
        body.append(r"\addplot[control!18,forget plot] fill between[of=low and high];")
    for c, label in b.marks:
        body.append(
            rf"\draw[quiet,dotted,thick] (axis cs:{c},0) -- (axis cs:{c},{high * 100:g}) "
            rf"node[anchor=north west,font=\footnotesize] {{{tex(label)}}};"
        )
    lines = [line for line in b.lines if line[1]]
    ends = _apart([line[-1][1] * 100 for _, line, _ in lines], high * 100 / 11)
    for (name, line, colour), at in zip(lines, ends):
        ink = INKS[colour][0]
        points = " ".join(f"({c},{v * 100:g})" for c, v in line)
        body.append(
            rf"\addplot[{ink},thick,mark=*,mark size=1.6pt] coordinates {{{points}}};"
            "\n"
            rf"\node[anchor=west,font=\footnotesize,xshift=5pt] at (axis cs:{line[-1][0]},{at:g}) {{{tex(name)}}};"
        )
    return _tex_figure(
        rf"width=0.82\linewidth,height=5.6cm,ymin=0,ymax={high * 100:g},ytick distance={step * 100:g},"
        rf"yticklabel={{\pgfmathprintnumber{{\tick}}\%}},xtick={{{','.join(map(str, _ticks(b)))}}},"
        rf"xlabel={{{tex(b.x)}}},ymajorgrids,grid style={{quiet!25}}",
        body,
        b.caption,
    )


def _tex_intervals(b: Intervals) -> str:
    low, high, step = _range(b)
    body = [
        rf"\draw[quiet] (axis cs:0,0.5) -- (axis cs:0,{len(b.rows) + 0.5});",
    ]
    for i, r in enumerate(b.rows, 1):
        ink = INKS[r.colour][0]
        if r.drift:
            body.append(
                rf"\fill[control!18] (axis cs:{-r.drift:g},{i - 0.3}) rectangle (axis cs:{r.drift:g},{i + 0.3});"
            )
        body.append(
            rf"\draw[{ink},thick] (axis cs:{r.low:g},{i}) -- (axis cs:{r.high:g},{i});"
            "\n"
            rf"\addplot[only marks,mark=*,mark size=2.2pt,draw={ink},thick,fill={ink if r.filled else 'white'}] coordinates {{({r.value:g},{i})}};"
            "\n"
            rf"\node[anchor=west,font=\footnotesize,xshift=6pt] at (axis cs:{high},{i}) {{{tex(r.text)}}};"
        )
    names, longest = b.names()
    labels = ",".join(rf"{{\color{{black}}{tex(name)}}}" for name in names)
    at = range(low, high + 1, step)
    ticks = ",".join(tex(b.tick(v)) for v in at)
    return _tex_figure(
        rf"width={0.88 - 0.01 * longest:.2f}\linewidth,height={1.9 + 0.75 * len(b.rows):g}cm,xmin={low},xmax={high},ymin=0.5,"
        rf"ymax={len(b.rows) + 0.5},y dir=reverse,xtick={{{','.join(map(str, at))}}},"
        rf"ytick={{{','.join(str(i + 1) for i in range(len(b.rows)))}}},"
        rf"yticklabels={{{labels}}},xticklabels={{{ticks}}},xlabel={{{b.axis()}}},xmajorgrids,grid style={{quiet!25}}",
        body,
        b.caption,
    )


def to_latex(report: Report) -> str:
    out = [
        PREAMBLE,
        rf"\title{{{tex(report.title)}}}",
        rf"\author{{{tex(report.subtitle)}}}",
        rf"\date{{{report.date}}}",
        r"\begin{document}",
        r"\maketitle",
    ]
    if report.summary:
        out.append(
            rf"\begin{{abstract}}\noindent {tex(report.summary)}\end{{abstract}}"
        )
    for b in report.blocks:
        if isinstance(b, Heading):
            out.append(rf"\room\section{{{tex(b.text)}}}")
        elif isinstance(b, Text):
            out.append(rf"{{\small {tex(b.text)}\par}}" if b.quiet else tex(b.text))
        elif isinstance(b, Quote):
            out.append(
                rf"\begin{{quote}}{tex(b.text)}\\{{\small\color{{quiet}}{tex(b.source)}}}\end{{quote}}"
            )
        elif isinstance(b, Table):
            out.append(_tex_table(b))
        elif isinstance(b, Intervals):
            out.append(_tex_intervals(b))
        elif _cycles(b):
            out.append(_tex_chart(b))
    return "\n\n".join([*out, r"\end{document}"]) + "\n"


# ─── PDF ─────────────────────────────────────────────────────────────────────

QUIET, RULE = "#56626d", "#d9dfe4"
# A word is set in the first face that has all its letters. Matplotlib brings all three.
# shortcut: none has Chinese or Hindi letters; the PDF says so and points to the web page.
FACES = ("STIXGeneral", "DejaVu Serif", "DejaVu Sans")
Word = tuple[str, str, bool, float]


@lru_cache(maxsize=None)
def _face(family: str, bold: bool) -> tuple[str, frozenset[int]]:
    from matplotlib.font_manager import FontProperties, findfont, get_font

    path = findfont(FontProperties(family=family, weight="bold" if bold else "normal"))
    return path, frozenset(get_font(path).get_charmap())


@lru_cache(maxsize=50_000)
def _measure(word: str, bold: bool) -> tuple[str, float, bool]:
    """The face for a word, its width at one point in inches, and if any letter is missing."""
    from matplotlib.font_manager import get_font

    missing = True
    for family in FACES:
        path, letters = _face(family, bold)
        if letters.issuperset(map(ord, word)):
            missing = False
            break
    font = get_font(path)
    font.set_size(100, 72)
    with warnings.catch_warnings(action="ignore"):
        font.set_text(word)
    return family, font.get_width_height()[0] / 64 / 72 / 100, missing


def _space(size: float) -> float:
    return size / 72 / 4


def _columns(
    b: Table, size: float, room: float, gap: float
) -> tuple[list[float], list[float]]:
    """The width each column needs to stay on one line, and what it gets, in inches."""

    def wide(text: str, bold: bool) -> float:
        words = [_measure(w, bold)[1] * size for w in text.split()]
        return sum(words) + _space(size) * max(0, len(words) - 1)

    needed = [
        max(wide(cell, i == 0) for i, cell in enumerate(column))
        for column in zip(b.head, *b.rows)
    ]
    widths, long = list(needed), set(range(len(needed)))
    spare = room - gap * (len(needed) - 1)
    while sum(needed[i] for i in long) > spare + 1e-9:
        short = {i for i in long if needed[i] <= spare / len(long)}
        if not short:
            # Long columns split what is left, with more for those that hold more.
            total = sum(needed[i] ** 0.5 for i in long)
            for i in long:
                widths[i] = spare * needed[i] ** 0.5 / total
            break
        spare -= sum(needed[i] for i in short)
        long -= short
    return needed, widths


class _Sheet:
    """Sets text, tables and charts on A4 pages in the manner of a LaTeX article."""

    W, H, EDGE = 8.27, 11.69, 1.0
    ROOM = W - 2 * EDGE

    def __init__(self, pages: Any) -> None:
        self.pages, self.page, self.figure = pages, 0, None
        self.missing = False
        self.turn()

    def turn(self) -> None:
        from matplotlib.figure import Figure

        self.finish()
        self.figure = Figure(figsize=(self.W, self.H))
        self.page += 1
        self.y = self.H - self.EDGE

    def finish(self) -> None:
        if self.figure:
            number = self.lines(str(self.page), 9, 1)[0]
            self.set(number, self.W / 2 - number[0][3] / 2, 0.55, 9, QUIET)
            self.pages.savefig(self.figure)

    def room(self, needed: float) -> None:
        if self.y - needed < self.EDGE:
            self.turn()

    def lines(
        self, text: str, size: float, across: float, strong: int = 0
    ) -> list[list[Word]]:
        """Words broken into lines. The first `strong` words are bold."""
        out: list[list[Word]] = [[]]
        used = 0.0
        for i, word in enumerate(text.split()):
            bold = i < strong
            wide = _measure(word, bold)[1] * size
            fits = max(1, int(len(word) * across / wide * 0.9)) if wide else 1
            parts = [word]
            if wide > across + 1e-6:
                parts = [word[k : k + fits] for k in range(0, len(word), fits)]
            for part in parts:
                family, unit, missing = _measure(part, bold)
                self.missing |= missing
                wide = unit * size
                if out[-1] and used + _space(size) + wide > across + 1e-6:
                    out.append([])
                    used = 0.0
                used += wide + (_space(size) if out[-1] else 0)
                out[-1].append((part, family, bold, wide))
        return out

    def set(
        self,
        line: list[Word],
        x: float,
        y: float,
        size: float,
        colour: str,
        gap: float = 0,
    ) -> None:
        """One line of words, each stretched away from the last by `gap`."""
        for word, family, bold, wide in line:
            self.figure.text(
                x / self.W,
                y / self.H,
                word,
                family=family,
                size=size,
                weight="bold" if bold else "normal",
                color=colour,
                parse_math=False,
            )
            x += wide + _space(size) + gap

    def write(
        self,
        text: str,
        size: float = 10.5,
        colour: str = INK,
        *,
        strong: int = 0,
        inset: float = 0,
        align: str = "justify",
        lead: float = 1.3,
    ) -> None:
        across = self.ROOM - 2 * inset
        lines = self.lines(text, size, across, strong)
        for i, line in enumerate(lines):
            self.room(size / 72 * lead)
            self.y -= size / 72 * lead
            between = len(line) - 1
            spare = across - sum(w[3] for w in line) - _space(size) * between
            x, gap = self.EDGE + inset, 0.0
            if align == "centre":
                x += spare / 2
            elif align == "justify" and between and i < len(lines) - 1:
                gap = min(spare / between, 1.5 * _space(size))
            self.set(line, x, self.y, size, colour, gap)

    def caption(self, label: str, text: str) -> None:
        text = f"{label} {text}"
        short = len(self.lines(text, 9, self.ROOM - 0.8, 2)) == 1
        self.write(text, 9, strong=2, inset=0.4, align="centre" if short else "justify")

    def rule(self, x: float, across: float, weight: float) -> None:
        from matplotlib.lines import Line2D

        ends = [x / self.W, (x + across) / self.W]
        self.figure.add_artist(
            Line2D(ends, [self.y / self.H] * 2, color=INK, lw=weight)
        )

    def table(self, b: Table, label: str) -> None:
        size, gap, lead = 9.0, 0.18, 0.16
        _, widths = _columns(b, size, self.ROOM, gap)
        right = b.figures()
        across = sum(widths) + gap * (len(widths) - 1)
        left = self.EDGE + (self.ROOM - across) / 2
        rows = [
            [
                self.lines(cell, size, w, 999 if i == 0 else 0)
                for cell, w in zip(row, widths)
            ]
            for i, row in enumerate([b.head, *b.rows])
        ]
        tall = [max(map(len, row)) * lead + 0.07 for row in rows]

        def draw(i: int) -> None:
            x = left
            for cell, w, figures in zip(rows[i], widths, right):
                for j, line in enumerate(cell):
                    wide = sum(p[3] for p in line) + _space(size) * (len(line) - 1)
                    at = x + w - wide if figures else x
                    self.set(line, at, self.y - 0.15 - lead * j, size, INK)
                x += w + gap
            self.y -= tall[i]

        def head() -> None:
            self.rule(left, across, 1)
            draw(0)
            self.rule(left, across, 0.5)

        # The caption stays with the first rows, and a new page repeats the head.
        self.room(0.4 + sum(tall[:3]))
        self.y -= 0.06
        self.caption(label, b.caption)
        self.y -= 0.08
        head()
        for i in range(1, len(rows)):
            if self.y - tall[i] < self.EDGE:
                self.turn()
                head()
            draw(i)
        self.rule(left, across, 1)
        self.y -= 0.2

    def axes(self, tall: float, left: float, right: float) -> Any:
        """Quiet axes in the next free part of the page."""
        self.room(tall + 1)
        self.y -= 0.12
        axes = self.figure.add_axes(
            (
                (self.EDGE + left) / self.W,
                (self.y - tall) / self.H,
                (self.ROOM - left - right) / self.W,
                tall / self.H,
            )
        )
        axes.spines[:].set_visible(False)
        axes.tick_params(labelsize=9, colors=QUIET, length=0)
        axes.set_axisbelow(True)
        self.y -= tall + 0.42
        return axes

    def label(self, axes: Any, text: str, at: tuple[float, float]) -> None:
        axes.annotate(
            text,
            at,
            xytext=(8, 0),
            textcoords="offset points",
            va="center",
            size=9,
            color=INK,
            annotation_clip=False,
            parse_math=False,
        )

    def chart(self, b: Chart, label: str) -> None:
        high, step = _scale(b)
        axes = self.axes(2.0, 0.42, 1.15)
        if len(b.band) > 1:
            axes.fill_between(*zip(*b.band), color=CONTROL, alpha=0.16, lw=0)
        for c, name in b.marks:
            axes.axvline(c, color=QUIET, lw=0.8, ls=":")
            axes.annotate(
                name,
                (c, high),
                xytext=(4, -9),
                textcoords="offset points",
                size=9,
                color=QUIET,
            )
        lines = [line for line in b.lines if line[1]]
        for _, line, colour in lines:
            axes.plot(
                *zip(*line),
                color=colour,
                lw=1.6,
                marker="o",
                ms=5,
                mec="white",
                mew=0.8,
                clip_on=False,
            )
        ends = _apart([line[-1][1] for _, line, _ in lines], high * 0.08)
        for (name, line, _), at in zip(lines, ends):
            self.label(axes, name, (line[-1][0], at))
        axes.set_ylim(0, high)
        axes.set_yticks([i * step for i in range(round(high / step) + 1)])
        axes.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
        axes.set_xticks(_ticks(b))
        axes.set_xlabel(b.x, size=9, color=QUIET)
        axes.grid(axis="y", color=RULE, lw=0.6)
        self.caption(label, b.caption)
        self.y -= 0.18

    def intervals(self, b: Intervals, label: str) -> None:
        low, high, step = _range(b)
        names, longest = b.names()
        axes = self.axes(0.36 * len(b.rows), 0.16 + 0.07 * longest, 1)
        axes.axvline(0, color=QUIET, lw=0.8)
        for i, r in enumerate(b.rows):
            if r.drift:
                axes.fill_betweenx(
                    [i - 0.3, i + 0.3],
                    -r.drift,
                    r.drift,
                    color=CONTROL,
                    alpha=0.16,
                    lw=0,
                )
            axes.plot([r.low, r.high], [i, i], color=r.colour, lw=1.6)
            axes.plot(
                [r.value],
                [i],
                "o",
                ms=6.5,
                mec=r.colour,
                mew=1.5,
                mfc=r.colour if r.filled else "white",
            )
            self.label(axes, r.text, (high, i))
        axes.set_xlim(low, high)
        axes.set_ylim(len(b.rows) - 0.5, -0.5)
        axes.set_yticks(range(len(b.rows)), names, color=INK)
        ticks = range(low, high + 1, step)
        axes.set_xticks(ticks, [b.tick(v) for v in ticks])
        axes.set_xlabel(b.axis(), size=9, color=QUIET)
        axes.grid(axis="x", color=RULE, lw=0.6)
        self.caption(label, b.caption)
        self.y -= 0.18


# Matplotlib's settings are shared by every thread, and one export at a time is kinder too.
_drawing = threading.Lock()


def to_pdf(report: Report) -> bytes:
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages

    buffer = io.BytesIO()
    style = {"font.family": FACES[0], "pdf.fonttype": 42}
    about = {
        "Title": report.title,
        "Creator": "ZELL",
        "CreationDate": datetime.now(timezone.utc),
    }
    with (
        _drawing,
        warnings.catch_warnings(action="ignore"),
        matplotlib.rc_context(style),
        PdfPages(buffer, metadata=about) as pages,
    ):
        sheet = _Sheet(pages)
        sheet.write(report.title, 17, align="centre", inset=0.3, lead=1.25)
        sheet.y -= 0.08
        sheet.write(report.subtitle, 11, align="centre")
        sheet.write(report.date, 11, align="centre")
        if report.summary:
            sheet.y -= 0.24
            sheet.write("Abstract", 9.5, strong=1, align="centre")
            sheet.y -= 0.05
            sheet.write(report.summary, 9.5, inset=0.42)
        sheet.y -= 0.1
        section = 0
        for b, label in _numbered(report.blocks):
            if isinstance(b, Heading):
                section += 1
                sheet.room(2.2)
                sheet.y -= 0.2
                sheet.write(f"{section}. {b.text}", 13, strong=999, align="left")
                sheet.y -= 0.1
            elif isinstance(b, Text):
                size, colour = (9, QUIET) if b.quiet else (10.5, INK)
                sheet.write(b.text, size, colour)
                sheet.y -= 0.08
            elif isinstance(b, Quote):
                tall = len(sheet.lines(b.text, 10.5, sheet.ROOM - 0.7))
                sheet.room(min(tall * 0.19 + 0.3, 4))
                sheet.write(b.text, 10.5, inset=0.35)
                sheet.write(b.source, 9, QUIET, inset=0.35, align="left")
                sheet.y -= 0.14
            elif isinstance(b, Table):
                sheet.table(b, label)
            elif isinstance(b, Intervals):
                sheet.intervals(b, label)
            elif _cycles(b):
                sheet.chart(b, label)
        if sheet.missing:
            sheet.write(
                "Some letters are missing from the fonts of this PDF. The web page export shows them all.",
                9,
                QUIET,
            )
        sheet.finish()
    return buffer.getvalue()


# ─── Data ────────────────────────────────────────────────────────────────────

COLUMNS = (
    "timeline study_arm seed run_id cycle after_branch agent_id name age country region role character "
    "emotion mood leaving destination trust trust_target action thoughts plan said"
).split()


def rows(run_id: str) -> list[dict[str, Any]]:
    """One row per agent and cycle: a branch with its controls, or a run with every branch."""
    runs = {r["run_id"]: r for r in db.list_simulation_runs()}
    run = runs.get(run_id)
    if not run:
        raise db.NotFound("Run not found.")
    if run["parent_run_id"]:
        arms = {a["run_id"]: a["arm"] for a in study.compare(run)["arms"]}
    else:
        arms = {i: runs[i]["arm"] for i in [run_id, *db.descendants(run_id)]}
    forks = {i: runs[i]["fork_cycle"] or 0 for i in arms if runs[i]["parent_run_id"]}
    first = min(forks.values(), default=0)
    out = []
    for arm_id, arm in arms.items():
        people = (db.load_checkpoint(arm_id, 0) or {}).get("agents", {})
        for r in db.get_answers(arm_id):
            who = people.get(r["agent_id"], {})
            out.append(
                {
                    "timeline": runs[arm_id]["label"] or runs[arm_id]["event_name"],
                    "study_arm": arm or "original",
                    "seed": runs[arm_id]["seed"],
                    "run_id": arm_id,
                    "cycle": r["cycle"],
                    "after_branch": int(r["cycle"] > forks.get(arm_id, first)),
                    "agent_id": r["agent_id"],
                    "name": r["agent_name"],
                    "age": who.get("age"),
                    "country": who.get("country"),
                    "region": r["agent_region"],
                    "role": r["agent_role"],
                    "character": who.get("personality_archetype"),
                    **{f"trait_{k}": v for k, v in (who.get("traits") or {}).items()},
                    "emotion": db.emotion_label(r),
                    "mood": r["mood"],
                    "leaving": int(bool(r["is_migrating"])),
                    "destination": r["migration_destination"],
                    "trust": r["trust_change"],
                    "trust_target": r["trust_target"],
                    "action": r["action"],
                    "thoughts": r["thoughts"],
                    "plan": r["plan"],
                    "said": r["said"],
                }
            )
    return out


def to_csv(run_id: str) -> str:
    data = rows(run_id)
    traits = sorted({k for r in data for k in r if k.startswith("trait_")})
    at = COLUMNS.index("character") + 1
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, [*COLUMNS[:at], *traits, *COLUMNS[at:]], restval="")
    writer.writeheader()
    for r in data:
        # Spreadsheets run cells that start like a formula. Text written by a model can.
        writer.writerow(
            {
                k: f"'{v}" if isinstance(v, str) and v[:1] in "=+-@" and v else v
                for k, v in r.items()
            }
        )
    return buffer.getvalue()


def to_jsonl(run_id: str) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows(run_id))
