"""One agent, one moment: build the prompt, ask the model, check the answer."""

from __future__ import annotations

import re
import zlib
from typing import Any

from app.services.llm import LLMError, get_llm
from app.services.population import ARCHETYPES, TRAITS
from app.simulation.memory import recall, remember

EMOTIONS = (
    "afraid angry ashamed calm confused curious determined grieving guilty hopeful "
    "indifferent joyful lonely proud relieved sad tired worried"
).split()
# Small models call almost anything “normal”, and lose track of signed numbers. Asked to
# compare with an ordinary week, they tell a bad event from a good one.
MOODS = {"much worse": -2, "worse": -1, "the same": 0, "better": 1, "much better": 2}
STEPS = ("day", "week", "month", "year")
NEWS = {
    "off": "",
    "neutral": "Report plainly, without taking sides.",
    "alarming": "Stress danger, uncertainty and what could go wrong next.",
    "reassuring": "Stress calm, order and what is being done to help.",
}
DEFAULT_CONDITIONS = {"step": "week", "news": "neutral", "contacts": True}


def step_of(run: dict[str, Any] | None) -> str:
    """What one cycle of a run stands for: a day, week, month or year."""
    return {**DEFAULT_CONDITIONS, **(run["conditions"] if run else {})}["step"]


TRUST = {"less": "decrease", "the same": "none", "more": "increase"}
# Long enough for what is asked, short enough to stop a small model going in circles.
_TEXT = {"type": "string", "maxLength": 420}
REPLY = {
    "thoughts": _TEXT,
    "emotion": {"type": "string", "enum": EMOTIONS},
    "life_now": {"type": "string", "enum": list(MOODS)},
    "action": _TEXT,
    "plan": _TEXT,
    "leaving": {"type": "boolean"},
    "destination": _TEXT,
    "move_reason": _TEXT,
    # Who, then what they did, then the verdict. Asked for a verdict first, a small model
    # often says "increase" and explains why it trusts someone less. Offered an empty
    # target, it hardly ever names anyone.
    "trust_target": _TEXT,
    "trust_reason": _TEXT,
    "trust": {"type": "string", "enum": list(TRUST)},
    "said": _TEXT,
}


def new_mind() -> dict[str, Any]:
    """The part of an agent that changes during a run."""
    return {
        "mood": 0,
        "emotion": "",
        "plan": "",
        "leaving": False,
        "destination": None,
        "said": "",
        "heard": {},  # event index -> [cycle it reached this agent, words they heard]
        "memory": [],
    }


def seed_for(*parts: Any) -> int:
    """A stable seed, so a branch asks each agent under its parent's conditions."""
    return zlib.crc32(":".join(map(str, parts)).encode()) & 0x7FFFFFFF


def where(agent: dict[str, Any]) -> str:
    parts = [agent.get("region"), agent.get("country")]
    return ", ".join(dict.fromkeys(p for p in parts if p)) or "an unnamed place"


def clean(text: Any) -> str:
    """Remove the quotes and markdown small models wrap around plain text."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", str(text or ""))
    text = re.sub(r"(\*\*|__|`+)(.+?)\1", r"\2", text, flags=re.DOTALL)
    text = re.sub(r"^\s*(?:[-*>]|#{1,6})\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" \"'“”‘’`*_")


def system_prompt(agent: dict[str, Any], limit: int = 2400) -> str:
    """Who the agent is: known facts, assigned traits, then the written persona."""
    lines = [
        f"You are {agent['name']}, {agent['age']} years old, living in {where(agent)}.",
        f"Occupation: {agent['role']}.",
    ]
    if agent.get("ethnicity"):
        lines.append(f"Background: {agent['ethnicity']}.")
    lines.append(ARCHETYPES.get(agent.get("personality_archetype") or "", ""))
    for name, level in (agent.get("traits") or {}).items():
        lines.append(TRAITS.get(name, {}).get(level, ""))
    if agent.get("persona"):
        lines.append("\nMore about you:\n" + agent["persona"][:limit])
    lines.append(
        "\nThink, decide and speak as this one person would. People like you do not all react "
        "the same way: let your own situation decide. Never mention being an AI or a simulation."
    )
    return "\n".join(filter(None, lines))


def _conditions(c: dict[str, Any]) -> str:
    """Turn environment readings into words, using only those that were set."""
    out = []
    if (t := c.get("temperature")) is not None:
        out.append(f"{t} °C")
    if (w := c.get("wind")) is not None:
        word = (
            "calm air"
            if w < 10
            else "a breeze"
            if w < 40
            else "strong wind"
            if w < 80
            else "violent wind"
        )
        out.append(f"{word} ({w} km/h)")
    if (r := c.get("rain")) is not None:
        word = (
            "dry"
            if r < 10
            else "some rain"
            if r < 50
            else "heavy rain"
            if r < 85
            else "flooding rain"
        )
        out.append(word)
    text = f"The weather: {', '.join(out)}." if out else ""
    if (x := c.get("conflict")) is not None:
        level = (
            "peaceful"
            if x < 15
            else "tense"
            if x < 45
            else "marked by regular violence"
            if x < 75
            else "at war"
        )
        text += f" Daily life around you is {level}."
    return text.strip()


def situation(
    agent: dict[str, Any],
    mind: dict[str, Any],
    run: dict[str, Any],
    cycle: int,
    brief: dict[str, Any],
) -> str:
    """Everything this agent knows at the start of a cycle, and nothing else."""
    conditions = {**DEFAULT_CONDITIONS, **run["conditions"]}
    step = conditions["step"]
    year = run["year"]
    lines = [f"It is the year {year}, {step} {cycle}."]
    if not 1970 <= year <= 2060:
        lines.append(
            "Your work, tools and ways of hearing news fit that year, not the present day."
        )
    lines.append(_conditions(conditions))
    fresh = [f"- {text}" for text in brief["events"]]
    if fresh:
        lines.append(f"\nNEW THIS {step.upper()}\n" + "\n".join(fresh))
    known = [f"- {step} {first}: {text}" for first, text in brief["known"]]
    if known:
        lines.append("\nYOU ALREADY KNOW\n" + "\n".join(known))
    if brief["news"]:
        lines.append("\nIN THE NEWS\n" + "\n".join(f"- {n}" for n in brief["news"]))
    if brief["contacts"]:
        lines.append(
            "\nPEOPLE YOU KNOW SAID\n"
            + "\n".join(f"- {name}: “{text}”" for _, name, text in brief["contacts"])
        )
    if mind["leaving"]:
        goal = mind["destination"] or "somewhere else"
        lines.append(f"\nYou have decided to leave {where(agent)} for {goal}.")
    past = recall(mind, cycle)
    if past:
        lines.append(
            "\nWHAT YOU HAVE DONE\n" + "\n".join(f"- {step} {c}: {t}" for c, t in past)
        )
        if mind["plan"]:
            lines.append(f"- You meant to: {mind['plan']}")
    if not fresh and not known and not brief["news"] and not brief["contacts"]:
        lines.append(f"\nNothing unusual has reached you. This is an ordinary {step}.")
    return "\n".join(filter(None, lines))


def _instructions(step: str) -> str:
    """What to answer. It is the same for everyone and comes first, so a model server can
    reuse what it has already read: about 40% of a prompt."""
    return f"""You will read who you are and what has happened to you. Answer as that person, in the first person, as JSON with these fields:
thoughts: what goes through your mind, two short sentences
emotion: the one word that fits best: {", ".join(EMOTIONS)}
life_now: compared with an ordinary {step}, your life this {step} is one of: {", ".join(MOODS)}
action: what you actually do this {step}, one concrete sentence
plan: what you intend to do next, one sentence
leaving: true only if you have decided to move away from where you live, otherwise false
destination: the city or country you are moving to, or "" if you are staying
move_reason: why you are leaving or staying, one sentence
trust_target: the person, company or institution you think about most because of what happened, in a few words
trust_reason: what they did, one sentence
trust: whether you trust them less, the same or more than before because of it
said: one sentence you say to a friend about all this, in your own way of talking

"""


def decide(
    agent: dict[str, Any],
    mind: dict[str, Any],
    run: dict[str, Any],
    cycle: int,
    brief: dict[str, Any],
) -> dict[str, Any]:
    """Ask for this cycle's decision. Raises LLMError if there is no usable answer."""
    step = step_of(run)
    raw = get_llm().generate_json(
        _instructions(step) + system_prompt(agent),
        situation(agent, mind, run, cycle, brief)
        + f"\n\nNow answer as {agent['name'].split()[0]}, as JSON.",
        REPLY,
        model=run["model"],
        temperature=run["temperature"],
        seed=seed_for(run["seed"], agent["id"], cycle),
    )
    answer = {k: clean(v) if isinstance(v, str) else v for k, v in raw.items()}
    if not answer["action"] or not answer["thoughts"]:
        raise LLMError("The model left the action or thoughts empty.")
    target = answer["trust_target"]
    # "None", "Nobody", "No particular institution"
    if re.match(r"(no|none|nobody|nothing|n/a)\b", target, re.IGNORECASE):
        target = None
    change = TRUST[answer["trust"]] if target else "none"
    leaving = answer["leaving"]
    destination = answer["destination"] if leaving else None
    if destination and destination.casefold() in {"none", "n/a", "unknown"}:
        destination = None
    return {
        "thoughts": answer["thoughts"],
        "emotion": answer["emotion"],
        "emotional_state": answer["emotion"].capitalize(),
        "mood": MOODS[answer["life_now"]],
        "action": answer["action"],
        "plan": answer["plan"],
        "said": answer["said"],
        "migration_intent": answer["move_reason"],
        "is_migrating": leaving,
        "migration_destination": destination or None,
        "trust_change": change,
        "trust_target": target if change != "none" else None,
        "trust_shift": answer["trust_reason"] if change != "none" else None,
        "is_less_trusting": change == "decrease",
    }


def absorb(mind: dict[str, Any], cycle: int, decision: dict[str, Any]) -> None:
    """Carry a decision forward into the agent's state and memory."""
    weight = 0.3 + 0.15 * abs(decision["mood"] - mind["mood"])
    text = f"I felt {decision['emotion']}. {decision['action']}"
    if decision["is_migrating"] != mind["leaving"]:
        weight += 0.3
        text += (
            f" I decided to leave for {decision['migration_destination'] or 'somewhere else'}."
            if decision["is_migrating"]
            else " I decided to stay after all."
        )
    if decision["trust_target"]:
        weight += 0.2
        verb = "less" if decision["is_less_trusting"] else "more"
        text += f" I trust {decision['trust_target']} {verb} now."
    remember(mind, cycle, text, min(weight, 1))
    mind.update(
        mood=decision["mood"],
        emotion=decision["emotion"],
        plan=decision["plan"],
        said=decision["said"],
        leaving=decision["is_migrating"],
        destination=decision["migration_destination"],
    )
