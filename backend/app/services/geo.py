"""Places: where agents live, and where they say they are going."""

from __future__ import annotations

import csv
import json
import random
import re
import statistics
import unicodedata
from functools import cache
from pathlib import Path
from typing import NamedTuple

DATA = Path(__file__).parents[1] / "data"


class Place(NamedTuple):
    name: str
    code: str
    lat: float
    lon: float
    population: int
    kind: str  # country, city or province


def _csv(name: str) -> list[dict[str, str]]:
    with open(DATA / name, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@cache
def countries() -> dict[str, dict]:
    """Every country with at least one province, keyed by ISO code."""
    return {
        row["code"]: {
            "code": row["code"],
            "name": row["name"],
            "continent": row["continent"],
            "population": int(row["population"]),
            "lat": float(row["lat"]),
            "lon": float(row["lon"]),
            "aliases": [a for a in row["aliases"].split("|") if a],
        }
        for row in _csv("countries.csv")
    }


@cache
def _provinces() -> tuple[dict[str, list[Place]], list[Place]]:
    """Provinces agents can live in by country, and all provinces for lookups."""
    records = json.loads((DATA / "States.json").read_text(encoding="utf-8"))
    parents = {str(r["parent_id"]) for r in records if r.get("parent_id")}
    homes: dict[str, list[Place]] = {}
    every = []
    for r in records:
        place = Place(
            r["name"],
            r["country_code"],
            float(r["latitude"]),
            float(r["longitude"]),
            int(r.get("population") or 0),
            "province",
        )
        every.append(place)
        # Regions that contain other provinces would count the same people twice.
        if str(r["id"]) not in parents:
            homes.setdefault(place.code, []).append(place)
    return homes, every


def sample_homes(
    rng: random.Random, count: int, codes: list[str] | None = None
) -> list[Place]:
    """Pick provinces in proportion to where people live.

    Country totals are complete. Province totals are not, so an unknown one gets
    the median of its country's known provinces.
    """
    known = countries()
    homes = _provinces()[0]
    pool = [c for c in (codes or known) if c in homes and known[c]["population"]]
    if not pool:
        raise ValueError("None of those countries are known.")
    picks = rng.choices(pool, [known[c]["population"] for c in pool], k=count)
    weights: dict[str, list[float]] = {}
    for code in set(picks):
        sizes = [p.population for p in homes[code]]
        typical = statistics.median([s for s in sizes if s] or [1])
        weights[code] = [s or typical for s in sizes]
    return [rng.choices(homes[c], weights[c])[0] for c in picks]


def country_code(name: str) -> str | None:
    """Resolve a country name, ISO code or common alias."""
    match = _gazetteer().get(_key(name), [])
    return next((p.code for p in match if p.kind == "country"), None)


def _key(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.replace(".", ""))
    plain = "".join(c for c in plain if not unicodedata.combining(c)).casefold()
    return " ".join(re.findall(r"\w+", plain))


@cache
def _gazetteer() -> dict[str, list[Place]]:
    index: dict[str, list[Place]] = {}
    for c in countries().values():
        place = Place(
            c["name"], c["code"], c["lat"], c["lon"], c["population"], "country"
        )
        for name in (c["name"], c["code"], *c["aliases"]):
            index.setdefault(_key(name), []).append(place)
    cities = [
        Place(
            r["name"],
            r["country"],
            float(r["lat"]),
            float(r["lon"]),
            int(r["population"]),
            "city",
        )
        for r in _csv("cities.csv")
    ]
    for place in cities + _provinces()[1]:
        index.setdefault(_key(place.name), []).append(place)
    return index


def find(text: str | None, home: str | None = None) -> Place | None:
    """Locate the place named in a free-text destination.

    `home` is the traveller's country. It settles names shared by several places
    when the text itself does not.
    """
    words = [m for m in re.finditer(r"[^\W_]+(?:['’.-][^\W_]+)*", text or "")]
    index = _gazetteer()
    found: list[list[Place]] = []
    i = 0
    while i < len(words):
        for size in range(min(5, len(words) - i), 0, -1):
            chunk = words[i : i + size]
            first, last = chunk[0][0], chunk[-1][0]
            # Ordinary words such as "nice", "central" or "in" are also places.
            if not first[0].isupper() or last.islower():
                continue
            if size == 1 and len(first) == 2 and not first.isupper():
                continue
            match = index.get(_key(" ".join(w[0] for w in chunk)))
            if match:
                found.append(match)
                i += size - 1
                break
        i += 1
    named = {p.code for match in found for p in match if p.kind == "country"}
    for match in found:
        local = [p for p in match if p.kind != "country"]
        for code in (*named, home):
            inside = [p for p in local if p.code == code]
            if inside:
                return max(inside, key=lambda p: p.population)
    for match in found:
        return next(
            (p for p in match if p.kind == "country"),
            max(match, key=lambda p: p.population),
        )
    return None
