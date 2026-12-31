"""Word search over recorded answers: TF-IDF cosine similarity on an inverted index.

Scores measure shared words, not meaning. Misspelled words fall back to the closest
word that agents actually used.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from difflib import get_close_matches
from threading import Lock
from typing import Any

logger = logging.getLogger(__name__)

STOPWORDS = frozenset(
    "a about after again all also am an and any are as at be been before being both but by can "
    "could did do does each even every few for from had has have he her his how i if in into is "
    "it its just may me might more most must my never no not now of on only or other our out over "
    "shall she should so still than that the their them then there these they this those to up us "
    "very was we well were what when which who will with would you your".split()
)


def _stem(word: str) -> str:
    """Drop common English endings, so “shuttles” finds “shuttle”."""
    for ending in ("ing", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def _terms(text: str) -> list[tuple[str, str]]:
    """(stem, original word) pairs, leaving out words that carry no topic."""
    return [
        (_stem(w), w)
        for w in re.findall(r"[^\W\d_]{2,}", text.casefold())
        if w not in STOPWORDS
    ]


class TFIDFIndex:
    def __init__(self) -> None:
        self._docs: dict[str, tuple[str, dict[str, Any], dict[str, float]]] = {}
        self._holders: dict[str, set[str]] = defaultdict(set)
        self._words: dict[str, str] = {}  # stem -> a word it came from
        self._lock = Lock()

    def add_document(
        self, doc_id: str, text: str, meta: dict[str, Any] | None = None
    ) -> None:
        """Add or replace a document."""
        terms = _terms(text)
        counts = Counter(stem for stem, _ in terms)
        with self._lock:
            for stem in self._docs.get(doc_id, ("", {}, {}))[2]:
                self._holders[stem].discard(doc_id)
            self._docs[doc_id] = (
                text,
                meta or {},
                {stem: n / len(terms) for stem, n in counts.items()},
            )
            for stem, word in terms:
                self._holders[stem].add(doc_id)
                self._words.setdefault(stem, word)

    def correct(self, query: str) -> tuple[list[tuple[str, str]], str | None]:
        """Query terms, with unknown words replaced by the closest known one."""
        out, changed = [], False
        with self._lock:
            for stem, word in _terms(query):
                if not self._holders.get(stem):
                    known = [w for s, w in self._words.items() if self._holders.get(s)]
                    close = [w for w in known if len(word) > 3 and w.startswith(word)][
                        :1
                    ]
                    close = close or get_close_matches(word, known, 1, 0.75)
                    if close:
                        stem, word, changed = _stem(close[0]), close[0], True
                out.append((stem, word))
        return out, " ".join(w for _, w in out) if changed else None

    def search(
        self,
        query: str,
        top_k: int | None = 20,
        response_ids: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        """Best matches first. `response_ids` limits which answers can match."""
        terms, _ = self.correct(query)
        counts = Counter(stem for stem, _ in terms)
        with self._lock:
            total = len(self._docs)
            idf = {
                stem: math.log((total + 1) / (len(holders) + 1)) + 1
                for stem, holders in self._holders.items()
                if holders
            }
            wanted = {s: n * idf[s] for s, n in counts.items() if s in idf}
            size = math.sqrt(sum(v * v for v in wanted.values()))
            scores = []
            for doc_id in {d for s in wanted for d in self._holders[s]}:
                _, meta, weights = self._docs[doc_id]
                if (
                    response_ids is not None
                    and meta.get("response_id") not in response_ids
                ):
                    continue
                dot = sum(weights.get(s, 0) * idf[s] * v for s, v in wanted.items())
                length = math.sqrt(sum((w * idf[s]) ** 2 for s, w in weights.items()))
                scores.append((dot / (length * size), doc_id))
            scores.sort(key=lambda s: (-s[0], s[1]))
            found = [
                (score, *self._docs[doc_id][:2]) for score, doc_id in scores[:top_k]
            ]
        return [
            {
                "score": round(score, 4),
                "meta": meta,
                "snippet": snippet(text, {word for _, word in terms}),
            }
            for score, text, meta in found
        ]

    def clear(self) -> None:
        with self._lock:
            self._docs.clear()
            self._holders.clear()
            self._words.clear()

    def size(self) -> int:
        return len(self._docs)


def snippet(text: str, words: set[str], width: int = 220) -> str:
    """The part of a text around its first match, cut between words."""
    stems = {_stem(w) for w in words}
    at = next(
        (
            m.start()
            for m in re.finditer(r"[^\W\d_]{2,}", text)
            if _stem(m[0].casefold()) in stems
        ),
        0,
    )
    if len(text) <= width:
        return text
    start = max(0, min(at - width // 3, len(text) - width))
    cut = text[start : start + width]
    if start:
        cut = "…" + cut.split(" ", 1)[-1]
    if start + width < len(text):
        cut = cut.rsplit(" ", 1)[0] + "…"
    return cut


_global_index = TFIDFIndex()


def get_search_index() -> TFIDFIndex:
    return _global_index


def search_responses(
    query: str, response_ids: set[int] | None, limit: int | None = None
) -> tuple[list[dict[str, Any]], str | None]:
    """Matches, plus the query that was used when words had to be corrected."""
    index = get_search_index()
    return index.search(query, limit, response_ids), index.correct(query)[1]


def index_entry(entry: dict[str, Any]) -> None:
    get_search_index().add_document(
        str(entry["response_id"]),
        entry["text_content"],
        {
            k: entry[k]
            for k in ("run_id", "response_id", "agent_id", "agent_name", "cycle")
        },
    )


def reload_index_from_db() -> int:
    """Rebuild the index from saved answers. Returns how many there are."""
    from app.simulation import db

    get_search_index().clear()
    for entry in db.get_search_entries():
        index_entry(entry)
    return get_search_index().size()
