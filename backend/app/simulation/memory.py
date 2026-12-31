"""What an agent remembers from one cycle to the next."""

from __future__ import annotations

from typing import Any

FADE = 0.8  # How much of a memory's weight is left after each cycle.
KEEP = 40


def remember(mind: dict[str, Any], cycle: int, text: str, weight: float) -> None:
    """Store a moment. Weight is 0 to 1: how much it mattered at the time."""
    mind["memory"].append([cycle, round(weight, 2), text])
    if len(mind["memory"]) > KEEP:
        # Forget the faintest moment, never the most recent ones.
        old = mind["memory"][:-3]
        old.remove(min(old, key=lambda m: _strength(m, cycle)))
        mind["memory"] = old + mind["memory"][-3:]


def recall(mind: dict[str, Any], cycle: int, limit: int = 5) -> list[tuple[int, str]]:
    """The last two moments plus the strongest older ones, oldest first."""
    recent = mind["memory"][-2:]
    older = sorted(
        mind["memory"][:-2], key=lambda m: _strength(m, cycle), reverse=True
    )[: max(0, limit - len(recent))]
    return [(m[0], m[2]) for m in sorted(older + recent, key=lambda m: m[0])]


def _strength(memory: list, cycle: int) -> float:
    return memory[1] * FADE ** (cycle - memory[0])
