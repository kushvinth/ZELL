"""Building populations: sampled, described in words, or imported from a file."""

from __future__ import annotations

import csv
import io
import random
from collections import Counter
from functools import cache
from typing import Any

from app import config
from app.services import geo
from app.services.llm import get_llm
from app.services.names import Namer
from app.simulation import db

# Adults by age, following the shape of the world's age structure.
AGE_BANDS = ((18, 29, 25), (30, 44, 29), (45, 59, 24), (60, 74, 16), (75, 85, 6))

# Assigned at random, never inferred from country or job. This keeps agents from
# collapsing into one average person and gives analyses known covariates.
TRAITS: dict[str, dict[str, str]] = {
    "risk": {
        "cautious": "You avoid risk and plan for the worst.",
        "balanced": "You weigh risks case by case.",
        "bold": "You take chances other people would not.",
    },
    "institutions": {
        "doubts": "You doubt officials, companies and the news.",
        "mixed": "You trust some institutions and not others.",
        "trusts": "You usually believe official sources.",
    },
    "savings": {
        "days": "You have almost no savings.",
        "months": "You could cover a few months without income.",
        "years": "You are financially secure.",
    },
    "roots": {
        "new": "You moved to the area in the last few years.",
        "settled": "You have lived in the area for over a decade.",
        "lifelong": "You have never lived anywhere else.",
    },
}
ARCHETYPES = {
    "Pragmatist": "You look for what works and move on.",
    "Guardian": "You put protecting your own people first.",
    "Visionary": "You think about where things are heading.",
    "Mediator": "You try to keep the peace.",
    "Rebel": "You push back when told what to do.",
}


@cache
def occupations() -> list[dict[str, Any]]:
    path = config.OCCUPATIONS_PATH or geo.DATA / "occupations.csv"
    with open(path, encoding="utf-8", newline="") as handle:
        return [
            {
                "label": r["label"],
                "group": r["group"],
                "weight": float(r["weight"]),
                "ages": (int(r["min_age"]), int(r["max_age"])),
            }
            for r in csv.DictReader(handle)
        ]


def _traits(rng: random.Random) -> dict[str, str]:
    return {name: rng.choice(list(levels)) for name, levels in TRAITS.items()}


def _new_id(rng: random.Random) -> str:
    return f"agent_{rng.getrandbits(48):012x}"


def draft(
    count: int,
    *,
    countries: list[str] | None = None,
    roles: list[str] | None = None,
    min_age: int = 18,
    max_age: int = 85,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Sample agents. The same seed and options always give the same people."""
    if not 1 <= count <= config.MAX_POPULATION:
        raise ValueError(f"Choose between 1 and {config.MAX_POPULATION:,} agents.")
    if not 18 <= min_age <= max_age <= 100:
        raise ValueError("Ages must run from 18 to 100, youngest first.")
    codes = []
    for name in countries or []:
        code = geo.country_code(name)
        if not code:
            raise ValueError(f"“{name}” isn't a country ZELL knows.")
        codes.append(code)
    rng = random.Random(seed)
    namer = Namer(rng)
    known = geo.countries()
    bands = [
        (max(low, min_age), min(high, max_age), weight)
        for low, high, weight in AGE_BANDS
        if low <= max_age and high >= min_age
    ] or [(min_age, max_age, 1)]
    agents = []
    for home in geo.sample_homes(rng, count, codes):
        low, high, _ = rng.choices(bands, [b[2] for b in bands])[0]
        age = rng.randint(low, high)
        if roles:
            role, group = rng.choice(roles), None
        else:
            open_to = [
                o for o in occupations() if o["ages"][0] <= age <= o["ages"][1]
            ] or occupations()
            job = rng.choices(open_to, [o["weight"] for o in open_to])[0]
            role, group = job["label"], job["group"]
        agents.append(
            {
                "id": _new_id(rng),
                "name": namer.name(home.code),
                "age": age,
                "role": role,
                "role_label": group,
                "region": home.name,
                "country": known[home.code]["name"],
                "lat": round(home.lat, 4),
                "lon": round(home.lon, 4),
                "personality_archetype": rng.choice(list(ARCHETYPES)),
                "traits": _traits(rng),
            }
        )
    return agents


def alike(people: list[dict[str, Any]], count: int, seed: int) -> list[dict[str, Any]]:
    """Other people, drawn to the same mix of countries, ages and roles."""
    rng = random.Random(seed)
    homes = Counter(rng.choice(people).get("country") for _ in range(count))
    ages = [min(100, max(18, p["age"])) for p in people if p.get("age")] or [18, 85]
    roles = [p["role"] for p in people]
    # Listed occupations are drawn by age, as they were the first time.
    if set(roles) <= {o["label"] for o in occupations()}:
        roles = None
    return [
        agent
        for country, n in homes.items()
        for agent in draft(
            n,
            countries=[country] if country else None,
            roles=roles,
            min_age=min(ages),
            max_age=max(ages),
            seed=rng.randrange(2**31),
        )
    ]


# ─── Import ──────────────────────────────────────────────────────────────────

_COLUMNS = {
    "name": "name full_name",
    "age": "age",
    "role": "role occupation job profession",
    "country": "country nation",
    "region": "region state province city town location place",
    "ethnicity": "ethnicity",
    "personality_archetype": "archetype personality_archetype personality",
    "lat": "lat latitude",
    "lon": "lon lng longitude",
    "about": "about bio persona description profile background",
}
_FIELD = {alias: field for field, names in _COLUMNS.items() for alias in names.split()}


def parse_csv(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Read a panel. Columns ZELL doesn't know become part of the persona.

    Returns the agents and a note for every row that was left out.
    """
    text = text.lstrip("\ufeff")
    # Spreadsheets in much of Europe save “CSV” with semicolons.
    delimiter = max(",;\t", key=text.partition("\n")[0].count)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    headers = {
        h: _FIELD.get(h.strip().lower().replace(" ", "_"))
        for h in reader.fieldnames or []
    }
    if not any(headers.values()):
        raise ValueError(
            "No usable columns. Include at least one of: name, age, role, country, region."
        )
    rng = random.Random()
    namer = Namer(rng)
    agents, problems = [], []
    for row in reader:
        line = reader.line_num
        known: dict[str, str] = {}
        extra = []
        for header, value in row.items():
            value = value.strip() if isinstance(value, str) else ""
            if not header or not value:
                continue
            if headers.get(header):
                known.setdefault(headers[header], value)
            else:
                extra.append(f"{header.strip()}: {value}")
        if not known:
            continue
        if len(agents) >= config.MAX_POPULATION:
            problems.append(
                f"Stopped at line {line}: the limit is {config.MAX_POPULATION:,}."
            )
            break
        try:
            age = int(float(known["age"])) if "age" in known else None
            if age is not None and not 0 < age < 120:
                raise ValueError
        except ValueError:
            problems.append(f"Line {line}: “{known['age']}” isn't an age.")
            continue
        code = geo.country_code(known["country"]) if "country" in known else None
        if "country" in known and not code:
            problems.append(f"Line {line}: unknown country “{known['country']}”.")
            continue
        place = geo.find(known.get("region", "").title(), code)
        code = code or (place.code if place else None)
        nation = geo.countries().get(code or "")
        spot = place if place and place.code == code else None
        try:
            lat, lon = float(known["lat"]), float(known["lon"])
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
        except (KeyError, ValueError):
            anchor = spot or (
                nation and geo.Place("", "", nation["lat"], nation["lon"], 0, "")
            )
            lat, lon = (anchor.lat, anchor.lon) if anchor else (None, None)
        agents.append(
            {
                "id": _new_id(rng),
                "name": known.get("name") or namer.name(code or ""),
                "age": age or rng.randint(25, 60),
                "role": known.get("role") or "Not stated",
                "region": known.get("region")
                or (nation or {}).get("name")
                or "Not stated",
                "country": (nation or {}).get("name"),
                "lat": lat,
                "lon": lon,
                "ethnicity": known.get("ethnicity"),
                "personality_archetype": known.get("personality_archetype")
                or rng.choice(list(ARCHETYPES)),
                "traits": _traits(rng),
                "about": "\n".join([known.get("about", ""), *extra]).strip(),
            }
        )
    return agents, problems


def add(
    agents: list[dict[str, Any]], *, allow_existing: bool = False
) -> list[dict[str, Any]]:
    """Store agents. Anyone imported with a description is ready to use."""
    db.save_agents(agents, limit=config.MAX_POPULATION, allow_existing=allow_existing)
    for agent in agents:
        if agent.get("about"):
            db.save_persona(agent["id"], {"About": agent["about"]})
    return agents


# ─── Description to form ─────────────────────────────────────────────────────

_WISH = {
    "count": {"type": "integer"},
    "countries": {"type": "array", "items": {"type": "string"}},
    "roles": {"type": "array", "items": {"type": "string"}},
    "min_age": {"type": "integer"},
    "max_age": {"type": "integer"},
}


def from_description(text: str) -> dict[str, Any]:
    """Turn a sentence into builder settings. Nothing is created here."""
    wish = get_llm().generate_json(
        "You turn a request for a group of people into settings. Use only what the request says "
        "or clearly implies. Leave lists empty when nothing is said. List countries by their "
        "common English names; expand regions into their countries. Roles are short job titles. "
        "If no number is given use 20. If no ages are given use 18 and 85.",
        text,
        _WISH,
        temperature=0,
        max_tokens=400,
    )
    codes = dict.fromkeys(filter(None, map(geo.country_code, wish["countries"])))
    low, high = sorted(max(18, min(100, wish[k])) for k in ("min_age", "max_age"))
    return {
        "count": max(1, min(config.MAX_POPULATION, wish["count"])),
        "countries": [geo.countries()[c]["name"] for c in codes],
        "roles": list(
            dict.fromkeys(r.strip()[:60] for r in wish["roles"] if r.strip())
        )[:12],
        "min_age": low,
        "max_age": high,
    }
