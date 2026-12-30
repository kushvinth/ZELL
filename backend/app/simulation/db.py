"""SQLite persistence for populations, runs, checkpoints and responses."""

import json
import logging
import sqlite3
import uuid
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from app import config

logger = logging.getLogger(__name__)

DB_PATH = config.DB_PATH

# Older releases stored canned text when the model was unreachable.
# Those rows are kept for the record and left out of every measurement.
ANSWERED = "COALESCE(source, 'model') != 'placeholder'"


class NotFound(LookupError):
    """The run or record asked for doesn't exist."""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a connection that commits on success, rolls back on error and closes."""
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous=NORMAL")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


_idle: sqlite3.Connection | None = None


def _hold_open() -> None:
    """Keep one idle connection. Without it, every close is the last one, and SQLite
    then copies its whole log to disk after each small write."""
    global _idle
    if _idle:
        _idle.close()
    _idle = sqlite3.connect(DB_PATH, check_same_thread=False)
    _idle.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()


SCHEMA = """
CREATE TABLE IF NOT EXISTS persona_sections (
    agent_id TEXT, section_name TEXT, content TEXT,
    PRIMARY KEY (agent_id, section_name)
);
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY, name TEXT, age INTEGER, ethnicity TEXT, role TEXT,
    region TEXT, personality_archetype TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS simulation_runs (
    run_id TEXT PRIMARY KEY, event_name TEXT NOT NULL, year INTEGER, cycles INTEGER,
    agent_count INTEGER, status TEXT DEFAULT 'running',
    started_at DATETIME DEFAULT CURRENT_TIMESTAMP, completed_at DATETIME
);
CREATE TABLE IF NOT EXISTS agent_responses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES simulation_runs(run_id),
    agent_id TEXT NOT NULL, agent_name TEXT, agent_role TEXT, agent_region TEXT,
    cycle INTEGER NOT NULL, thoughts TEXT, emotional_state TEXT, action TEXT,
    plan TEXT, migration_intent TEXT, trust_shift TEXT,
    trust_change TEXT DEFAULT 'none', trust_target TEXT,
    is_less_trusting INTEGER DEFAULT 0, is_migrating INTEGER DEFAULT 0,
    migration_destination TEXT, raw_response TEXT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS search_index (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
    response_id INTEGER NOT NULL REFERENCES agent_responses(id),
    agent_id TEXT NOT NULL, text_content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_relationships (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, cycle INTEGER,
    source_agent_id TEXT NOT NULL, source_agent_name TEXT,
    target_agent_id TEXT NOT NULL, target_agent_name TEXT,
    relation_type TEXT NOT NULL, weight REAL DEFAULT 1.0, context TEXT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
);
-- Everything needed to resume a society from the end of a cycle.
CREATE TABLE IF NOT EXISTS checkpoints (
    run_id TEXT NOT NULL, cycle INTEGER NOT NULL, state BLOB NOT NULL,
    PRIMARY KEY (run_id, cycle)
);
-- What reached each agent. kind is broadcast, news or contact, and only a
-- contact has a source agent. event indexes the run's schedule.
CREATE TABLE IF NOT EXISTS exposures (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
    cycle INTEGER NOT NULL, agent_id TEXT NOT NULL, kind TEXT NOT NULL,
    source_agent_id TEXT, event INTEGER, content TEXT
);
CREATE TABLE IF NOT EXISTS bulletins (
    run_id TEXT NOT NULL, cycle INTEGER NOT NULL, place TEXT NOT NULL, content TEXT,
    PRIMARY KEY (run_id, cycle, place)
);
CREATE TABLE IF NOT EXISTS interviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT NOT NULL, agent_name TEXT,
    run_id TEXT, cycle INTEGER, question TEXT NOT NULL, answer TEXT NOT NULL,
    model TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS polls (
    id TEXT PRIMARY KEY, run_id TEXT, cycle INTEGER, question TEXT NOT NULL,
    options TEXT NOT NULL, audience TEXT, status TEXT NOT NULL, asked INTEGER,
    model TEXT, error TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS poll_answers (
    poll_id TEXT NOT NULL, agent_id TEXT NOT NULL, agent_name TEXT, agent_role TEXT,
    agent_region TEXT, country TEXT, choice INTEGER NOT NULL, reason TEXT,
    PRIMARY KEY (poll_id, agent_id)
);
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, agent_id TEXT,
    question TEXT NOT NULL, evidence TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS idx_responses_run ON agent_responses(run_id, cycle);
CREATE INDEX IF NOT EXISTS idx_responses_agent ON agent_responses(agent_id);
CREATE INDEX IF NOT EXISTS idx_search_run ON search_index(run_id);
CREATE INDEX IF NOT EXISTS idx_relationships_run ON agent_relationships(run_id);
CREATE INDEX IF NOT EXISTS idx_relationships_source ON agent_relationships(source_agent_id);
CREATE INDEX IF NOT EXISTS idx_relationships_target ON agent_relationships(target_agent_id);
CREATE INDEX IF NOT EXISTS idx_exposures_run ON exposures(run_id, cycle);
"""

# Columns added after the first release. Existing databases gain them in place.
ADDED_COLUMNS = {
    "agent_responses": {
        "trust_shift": "TEXT",
        "trust_change": "TEXT DEFAULT 'none'",
        "trust_target": "TEXT",
        "is_less_trusting": "INTEGER DEFAULT 0",
        "emotion": "TEXT",
        "mood": "INTEGER",
        "said": "TEXT",
        "source": "TEXT DEFAULT 'model'",
    },
    "simulation_runs": {
        "parent_run_id": "TEXT",
        "fork_cycle": "INTEGER",
        "study_id": "TEXT",
        "study_cycle": "INTEGER",
        "arm": "TEXT DEFAULT 'original'",
        "repeat_of": "TEXT",
        "label": "TEXT",
        "notes": "TEXT",
        "pinned": "INTEGER DEFAULT 0",
        "schedule": "TEXT",
        "conditions": "TEXT",
        "model": "TEXT",
        "temperature": "REAL",
        "seed": "INTEGER",
        "error": "TEXT",
    },
    "agents": {
        "role_label": "TEXT",
        "country": "TEXT",
        "lat": "REAL",
        "lon": "REAL",
        "traits": "TEXT",
        "persona_status": "TEXT DEFAULT 'none'",
    },
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db() -> None:
    """Create missing tables and columns without touching existing rows."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        for table, columns in ADDED_COLUMNS.items():
            present = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})")
            }
            for name, kind in columns.items():
                if name not in present:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        conn.execute(
            "UPDATE agent_responses SET source='placeholder' "
            "WHERE raw_response='(fallback)' AND source != 'placeholder'"
        )
    _hold_open()
    logger.info("Database ready at %s", DB_PATH.absolute())


def _rows(sql: str, params: Any = ()) -> List[Dict[str, Any]]:
    with connect() as conn:
        return [dict(row) for row in conn.execute(sql, params)]


# ─── Settings ────────────────────────────────────────────────────────────────


def get_setting(key: str, default: Any = None) -> Any:
    rows = _rows("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(rows[0]["value"]) if rows else default


def set_setting(key: str, value: Any) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value))
        )


# ─── Agents and personas ─────────────────────────────────────────────────────

AGENT_FIELDS = (
    "id",
    "name",
    "age",
    "ethnicity",
    "role",
    "role_label",
    "region",
    "country",
    "lat",
    "lon",
    "personality_archetype",
    "traits",
)


def _agent(row: Dict[str, Any]) -> Dict[str, Any]:
    row["traits"] = json.loads(row.get("traits") or "{}")
    return row


def save_agents(
    agents: List[Dict[str, Any]],
    *,
    limit: int | None = None,
    allow_existing: bool = True,
) -> None:
    """Insert or update population rows, keeping any generated persona status."""
    names = ", ".join(AGENT_FIELDS)
    values = ", ".join(f":{f}" for f in AGENT_FIELDS)
    changes = ", ".join(f"{f}=excluded.{f}" for f in AGENT_FIELDS[1:])
    with connect() as conn:
        if limit is not None:
            conn.execute("BEGIN IMMEDIATE")
            ids = {agent["id"] for agent in agents}
            existing = {
                row["id"]
                for row in conn.execute("SELECT id FROM agents WHERE name IS NOT NULL")
            }
            if len(ids) != len(agents) or (not allow_existing and ids & existing):
                raise ValueError(
                    "Agent IDs already exist. Choose a different population seed."
                )
            if len(ids - existing) > max(0, limit - len(existing)):
                raise ValueError(
                    f"The population limit is {limit:,}. There is room for "
                    f"{max(0, limit - len(existing)):,} more agents."
                )
        conn.executemany(
            f"INSERT INTO agents ({names}) VALUES ({values}) "
            f"ON CONFLICT(id) DO UPDATE SET {changes}",
            [
                {f: a.get(f) for f in AGENT_FIELDS}
                | {"traits": json.dumps(a.get("traits") or {})}
                for a in agents
            ],
        )


def list_agent_rows() -> List[Dict[str, Any]]:
    # Releases before the population table was used wrote rows with only an ID.
    return [
        _agent(row)
        for row in _rows("SELECT * FROM agents WHERE name IS NOT NULL ORDER BY rowid")
    ]


def get_agent(agent_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows("SELECT * FROM agents WHERE id=? AND name IS NOT NULL", (agent_id,))
    return _agent(rows[0]) if rows else None


def count_agents() -> int:
    return _rows("SELECT COUNT(*) AS n FROM agents WHERE name IS NOT NULL")[0]["n"]


def delete_agents(ids: Optional[List[str]] = None) -> int:
    """Remove agents and their personas. Recorded responses stay with their runs."""
    with connect() as conn:
        if ids is None:
            conn.execute("DELETE FROM persona_sections")
            return conn.execute("DELETE FROM agents").rowcount
        keys = [(i,) for i in ids]
        conn.executemany("DELETE FROM persona_sections WHERE agent_id=?", keys)
        return conn.executemany("DELETE FROM agents WHERE id=?", keys).rowcount


def set_persona_status(ids: List[str], status: str) -> None:
    with connect() as conn:
        conn.executemany(
            "UPDATE agents SET persona_status=? WHERE id=?", [(status, i) for i in ids]
        )


def save_persona(agent_id: str, sections: Dict[str, str]) -> None:
    with connect() as conn:
        found = conn.execute(
            "UPDATE agents SET persona_status='ready' WHERE id=?", (agent_id,)
        ).rowcount
        if (
            found
        ):  # Otherwise the agent was removed while its persona was being written.
            conn.executemany(
                "INSERT OR REPLACE INTO persona_sections VALUES (?, ?, ?)",
                [(agent_id, name, text) for name, text in sections.items()],
            )


def get_persona_sections(agent_id: str) -> Dict[str, str]:
    rows = _rows(
        "SELECT section_name, content FROM persona_sections WHERE agent_id=? ORDER BY rowid",
        (agent_id,),
    )
    return {row["section_name"]: row["content"] for row in rows}


# ─── Runs ────────────────────────────────────────────────────────────────────


def _run(row: Dict[str, Any]) -> Dict[str, Any]:
    schedule = json.loads(row.get("schedule") or "null")
    row["schedule"] = schedule or [{"cycle": 1, "event": row["event_name"]}]
    row["conditions"] = json.loads(row.get("conditions") or "{}")
    row["pinned"] = bool(row.get("pinned"))
    return row


def create_simulation_run(
    event_name: str,
    year: int,
    cycles: int,
    agent_count: int,
    *,
    initial_state: Optional[Dict[str, Any]] = None,
    **extra: Any,
) -> str:
    """Create a run and return its ID. `cycles` is the last cycle it will reach."""
    run = {
        "run_id": str(uuid.uuid4()),
        "event_name": event_name,
        "year": year,
        "cycles": cycles,
        "agent_count": agent_count,
        "started_at": now(),
        **extra,
    }
    for key in ("schedule", "conditions"):
        if key in run:
            run[key] = json.dumps(run[key], ensure_ascii=False)
    with connect() as conn:
        conn.execute(
            f"INSERT INTO simulation_runs ({', '.join(run)}) "
            f"VALUES ({', '.join(':' + k for k in run)})",
            run,
        )
        if initial_state is not None:
            _save_checkpoint(conn, run["run_id"], 0, initial_state)
    return run["run_id"]


def update_run(run_id: str, **changes: Any) -> None:
    with connect() as conn:
        conn.execute(
            f"UPDATE simulation_runs SET {', '.join(k + '=:' + k for k in changes)} "
            "WHERE run_id=:run_id",
            {**changes, "run_id": run_id},
        )
        if "label" in changes:  # Unchanged reruns go by the name of what they repeat.
            conn.execute(
                "UPDATE simulation_runs SET label=? WHERE parent_run_id=? AND arm='unchanged'",
                (changes["label"], run_id),
            )


def complete_simulation_run(run_id: str) -> None:
    update_run(run_id, status="completed", completed_at=now(), error=None)


def recover_unfinished() -> int:
    """A restart ends whatever was in flight. Finished cycles stay usable."""
    for run in _rows(
        "SELECT run_id FROM simulation_runs WHERE status IN ('running','queued')"
    ):
        saved = checkpoint_cycles(run["run_id"])
        if saved:
            truncate_run(run["run_id"], saved[-1])
    with connect() as conn:
        conn.execute(
            "UPDATE agents SET persona_status='failed' WHERE persona_status='queued'"
        )
        conn.execute(
            "UPDATE polls SET status='interrupted' WHERE status IN ('running','queued')"
        )
        return conn.execute(
            "UPDATE simulation_runs SET status='interrupted', completed_at=?, "
            "error='The server stopped before this run finished.' "
            "WHERE status IN ('running','queued')",
            (now(),),
        ).rowcount


def list_simulation_runs() -> List[Dict[str, Any]]:
    """List runs, newest first."""
    return [
        _run(row)
        for row in _rows(
            "SELECT * FROM simulation_runs ORDER BY started_at DESC, rowid DESC"
        )
    ]


def get_simulation_run(run_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows("SELECT * FROM simulation_runs WHERE run_id=?", (run_id,))
    return _run(rows[0]) if rows else None


def descendants(run_id: str) -> List[str]:
    """IDs of every run forked from this one, at any depth."""
    return [
        row["run_id"]
        for row in _rows(
            """WITH RECURSIVE tree(id) AS (
                SELECT run_id FROM simulation_runs WHERE parent_run_id=?
                UNION SELECT r.run_id FROM simulation_runs r JOIN tree ON r.parent_run_id=tree.id
            ) SELECT id AS run_id FROM tree""",
            (run_id,),
        )
    ]


RUN_TABLES = (
    "agent_responses",
    "search_index",
    "agent_relationships",
    "checkpoints",
    "exposures",
    "bulletins",
    "interviews",
    "findings",
)


def delete_runs(run_ids: List[str]) -> None:
    keys = [(i,) for i in run_ids]
    with connect() as conn:
        conn.executemany(
            "DELETE FROM poll_answers WHERE poll_id IN (SELECT id FROM polls WHERE run_id=?)",
            keys,
        )
        for table in (*RUN_TABLES, "polls", "simulation_runs"):
            conn.executemany(f"DELETE FROM {table} WHERE run_id=?", keys)


def truncate_run(run_id: str, cycle: int) -> None:
    """Drop everything recorded after a cycle so the run can continue from it."""
    with connect() as conn:
        conn.execute(
            "DELETE FROM search_index WHERE response_id IN "
            "(SELECT id FROM agent_responses WHERE run_id=? AND cycle>?)",
            (run_id, cycle),
        )
        for table in (
            "agent_responses",
            "agent_relationships",
            "checkpoints",
            "exposures",
            "bulletins",
        ):
            conn.execute(
                f"DELETE FROM {table} WHERE run_id=? AND cycle>?", (run_id, cycle)
            )


def published_cycles(
    run_field: str, cycle_field: str, fallback: str = "2147483647"
) -> str:
    """Bound responses to saved cycles, while retaining pre-checkpoint history."""
    return (
        f"{cycle_field} <= COALESCE((SELECT MAX(cp.cycle) FROM checkpoints cp "
        f"WHERE cp.run_id={run_field}), {fallback})"
    )


def history(
    run_id: str, *, published: bool = False, alias: str = ""
) -> tuple[str, Dict[str, Any]]:
    """SQL condition and parameters covering a run plus the cycles it inherited.

    A branch stores only its own cycles. Everything up to the fork belongs to its
    parent, so reading a branch means reading that part of the parent as well.
    """
    spans, last = [], None
    current: Optional[str] = run_id
    while current:
        rows = _rows(
            "SELECT parent_run_id, fork_cycle FROM simulation_runs WHERE run_id=?",
            (current,),
        )
        fork = (rows[0]["fork_cycle"] or 0) if rows else 0
        spans.append((current, fork, last))
        parent = rows[0]["parent_run_id"] if rows else None
        last = fork if last is None else min(fork, last)
        current = parent if parent not in {s[0] for s in spans} else None
    clauses, params = [], {}
    run_field, cycle_field = f"{alias}run_id", f"{alias}cycle"
    for i, (span_id, after, until) in enumerate(spans):
        clause = f"{run_field}=:h{i} AND COALESCE({cycle_field}, 1)>:a{i}"
        params.update({f"h{i}": span_id, f"a{i}": after})
        if until is not None:
            clause += f" AND {cycle_field}<=:u{i}"
            params[f"u{i}"] = until
        if published:
            fallback = f":a{i}" if after or (i + 1 < len(spans)) else "2147483647"
            clause += " AND " + published_cycles(
                f":h{i}", f"COALESCE({cycle_field},1)", fallback
            )
        clauses.append(f"({clause})")
    return f"({' OR '.join(clauses)})", params


# ─── Checkpoints ─────────────────────────────────────────────────────────────


def _save_checkpoint(
    conn: sqlite3.Connection, run_id: str, cycle: int, state: Dict[str, Any]
) -> None:
    blob = zlib.compress(json.dumps(state, ensure_ascii=False).encode())
    conn.execute(
        "INSERT OR REPLACE INTO checkpoints VALUES (?, ?, ?)", (run_id, cycle, blob)
    )


def save_checkpoint(run_id: str, cycle: int, state: Dict[str, Any]) -> None:
    with connect() as conn:
        _save_checkpoint(conn, run_id, cycle, state)


def load_checkpoint(run_id: str, cycle: int) -> Optional[Dict[str, Any]]:
    """Find the state at the end of a cycle, looking through inherited history."""
    where, params = history(run_id)
    # Cycle 0 is the starting population and is stored on the original run.
    where = where.replace("COALESCE(cycle, 1)>", "cycle>=")
    rows = _rows(
        f"SELECT state FROM checkpoints WHERE {where} AND cycle=:cycle",
        {**params, "cycle": cycle},
    )
    return json.loads(zlib.decompress(rows[0]["state"])) if rows else None


def checkpoint_cycles(run_id: str) -> List[int]:
    where, params = history(run_id)
    where = where.replace("COALESCE(cycle, 1)>", "cycle>=")
    return [
        row["cycle"]
        for row in _rows(
            f"SELECT DISTINCT cycle FROM checkpoints WHERE {where} ORDER BY cycle",
            params,
        )
    ]


# ─── Responses ───────────────────────────────────────────────────────────────

RESPONSE_FIELDS = (
    "thoughts",
    "emotional_state",
    "emotion",
    "mood",
    "action",
    "said",
    "plan",
    "migration_intent",
    "trust_shift",
    "trust_change",
    "trust_target",
    "is_less_trusting",
    "is_migrating",
    "migration_destination",
    "raw_response",
)


def save_agent_response(
    run_id: str,
    agent_id: str,
    agent_name: str,
    agent_role: str,
    agent_region: str,
    cycle: int,
    decision: Dict[str, Any],
) -> int:
    """Persist one agent decision and return its row ID."""
    row = {field: decision.get(field) for field in RESPONSE_FIELDS}
    row |= {
        "run_id": run_id,
        "agent_id": agent_id,
        "agent_name": agent_name,
        "agent_role": agent_role,
        "agent_region": agent_region,
        "cycle": cycle,
        "trust_change": decision.get("trust_change") or "none",
        "is_less_trusting": int(bool(decision.get("is_less_trusting"))),
        "is_migrating": int(bool(decision.get("is_migrating"))),
    }
    with connect() as conn:
        return conn.execute(
            f"INSERT INTO agent_responses ({', '.join(row)}) "
            f"VALUES ({', '.join(':' + k for k in row)})",
            row,
        ).lastrowid


def get_run_responses(
    run_id: str,
    page: int = 1,
    per_page: int = 50,
    cycle: Optional[int] = None,
    region: Optional[str] = None,
    migrating_only: bool = False,
    less_trusting_only: bool = False,
    agent_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Get a page of responses, including cycles inherited from a parent run."""
    where, params = history(run_id, published=True)
    where += f" AND {ANSWERED}"
    for value, column in (
        (cycle, "cycle"),
        (region, "agent_region"),
        (agent_id, "agent_id"),
    ):
        if value is not None and value != "":
            where += f" AND {column}=:{column}"
            params[column] = value
    if migrating_only:
        where += " AND is_migrating=1"
    if less_trusting_only:
        where += " AND is_less_trusting=1"
    with connect() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM agent_responses WHERE {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM agent_responses WHERE {where} ORDER BY cycle, id "
            "LIMIT :limit OFFSET :offset",
            {**params, "limit": per_page, "offset": (page - 1) * per_page},
        ).fetchall()
    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": max(1, -(-total // per_page)),
        "responses": [dict(r) for r in rows],
    }


def get_answers(run_id: str, *, agent_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every usable answer in a run's history, in order."""
    where, params = history(run_id, published=True)
    if agent_id:
        where += " AND agent_id=:agent_id"
        params["agent_id"] = agent_id
    return _rows(
        f"SELECT * FROM agent_responses WHERE {where} AND {ANSWERED} ORDER BY cycle, id",
        params,
    )


def last_cycles() -> Dict[str, int]:
    """The last finished cycle of each run."""
    return {
        row["run_id"]: row["cycle"]
        for row in _rows(
            "SELECT run_id, MAX(cycle) AS cycle FROM checkpoints GROUP BY run_id"
        )
    }


def cycle_points() -> Dict[str, List[Dict[str, Any]]]:
    """Headline figures for every cycle a run recorded itself."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for row in _rows(
        f"""SELECT r.run_id, r.cycle, COUNT(*) AS answers, SUM(r.is_migrating) AS leaving,
            SUM(r.is_less_trusting) AS trust_fell, AVG(r.mood) AS mood
        FROM agent_responses r WHERE {ANSWERED}
        AND {
            published_cycles(
                "r.run_id",
                "r.cycle",
                "(SELECT COALESCE(sr.fork_cycle, 2147483647) FROM simulation_runs sr "
                "WHERE sr.run_id=r.run_id)",
            )
        }
        GROUP BY r.run_id, r.cycle ORDER BY r.cycle"""
    ):
        out.setdefault(row.pop("run_id"), []).append(row)
    return out


def get_responses_by_id(ids: List[int]) -> Dict[int, Dict[str, Any]]:
    rows = _rows(
        "SELECT * FROM agent_responses WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),),
    )
    return {row["id"]: row for row in rows}


def emotion_label(row: Dict[str, Any]) -> str:
    """One lowercase label per response. Older rows only have a sentence."""
    text = row.get("emotion") or row.get("emotional_state") or ""
    words = str(text).lower().replace(".", " ").replace(",", " ").split()
    return words[0].strip("\"'*:;!?()[]") if words else "unknown"


def get_run_evolution(run_id: str) -> List[Dict[str, Any]]:
    """Per-cycle counts from every recorded response in a run's history."""
    where, params = history(run_id, published=True)
    cycles: Dict[int, Dict[str, Any]] = {}
    for row in _rows(
        "SELECT run_id, cycle, is_migrating, is_less_trusting, trust_change, mood, "
        f"emotion, emotional_state FROM agent_responses WHERE {where} AND {ANSWERED} "
        "ORDER BY cycle",
        params,
    ):
        c = cycles.setdefault(
            row["cycle"],
            {
                "cycle": row["cycle"],
                "inherited": row["run_id"] != run_id,
                "agent_count": 0,
                "migrating_count": 0,
                "less_trusting_count": 0,
                "more_trusting_count": 0,
                "moods": [],
                "emotion_breakdown": {},
            },
        )
        c["agent_count"] += 1
        c["migrating_count"] += row["is_migrating"] or 0
        c["less_trusting_count"] += row["is_less_trusting"] or 0
        c["more_trusting_count"] += row["trust_change"] == "increase"
        if row["mood"] is not None:
            c["moods"].append(row["mood"])
        label = emotion_label(row)
        c["emotion_breakdown"][label] = c["emotion_breakdown"].get(label, 0) + 1
    for c in cycles.values():
        moods = c.pop("moods")
        c["mood"] = round(sum(moods) / len(moods), 3) if moods else None
        ranked = sorted(c["emotion_breakdown"].items(), key=lambda kv: (-kv[1], kv[0]))
        c["emotion_breakdown"] = dict(ranked[:6])
    return list(cycles.values())


def get_agent_history(agent_id: str) -> List[Dict[str, Any]]:
    """Every response recorded for an agent, across all runs."""
    return _rows(
        f"""SELECT ar.*, sr.event_name, sr.year FROM agent_responses ar
        JOIN simulation_runs sr USING (run_id)
        WHERE ar.agent_id=? AND {ANSWERED} AND
        {published_cycles("ar.run_id", "ar.cycle", "CASE WHEN sr.parent_run_id IS NULL THEN 2147483647 ELSE sr.fork_cycle END")}
        ORDER BY ar.id""",
        (agent_id,),
    )


# ─── Search ──────────────────────────────────────────────────────────────────


def save_search_entry(
    run_id: str, response_id: int, agent_id: str, text_content: str
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO search_index (run_id, response_id, agent_id, text_content) "
            "VALUES (?, ?, ?, ?)",
            (run_id, response_id, agent_id, text_content),
        )


def get_search_entries(
    run_id: Optional[str] = None, *, cycle: int | None = None
) -> List[Dict[str, Any]]:
    """Indexed text joined to the response it came from."""
    where, params = (
        history(run_id, published=True, alias="r.")
        if run_id
        else (
            published_cycles(
                "r.run_id",
                "r.cycle",
                "CASE WHEN sr.parent_run_id IS NULL THEN 2147483647 ELSE sr.fork_cycle END",
            ),
            {},
        )
    )
    if cycle is not None:
        where += " AND r.cycle=:cycle"
        params["cycle"] = cycle
    return _rows(
        f"""SELECT s.*, r.agent_name, r.agent_role, r.agent_region, r.cycle
        FROM search_index s JOIN agent_responses r ON r.id=s.response_id
        JOIN simulation_runs sr ON sr.run_id=r.run_id
        WHERE {ANSWERED} AND {where}""",
        params,
    )


# ─── Relationships and exposure ──────────────────────────────────────────────


def save_agent_relationship(
    run_id: str,
    source_agent_id: str,
    source_agent_name: str,
    target_agent_id: str,
    target_agent_name: str,
    relation_type: str,
    weight: float = 1.0,
    context: str = "",
    cycle: Optional[int] = None,
) -> int:
    with connect() as conn:
        return conn.execute(
            """INSERT INTO agent_relationships
            (run_id, cycle, source_agent_id, source_agent_name, target_agent_id,
             target_agent_name, relation_type, weight, context)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id,
                cycle,
                source_agent_id,
                source_agent_name,
                target_agent_id,
                target_agent_name,
                relation_type,
                weight,
                context,
            ),
        ).lastrowid


def get_run_relationships(run_id: str) -> List[Dict[str, Any]]:
    """Interactions recorded during a run. Rows without a cycle were generated."""
    where, params = history(run_id, published=True)
    return _rows(
        f"SELECT * FROM agent_relationships WHERE {where} AND cycle IS NOT NULL ORDER BY id",
        params,
    )


def save_exposures(rows: List[tuple]) -> None:
    with connect() as conn:
        conn.executemany(
            "INSERT INTO exposures "
            "(run_id, cycle, agent_id, kind, source_agent_id, event, content) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )


def get_exposures(
    run_id: str, cycle: Optional[int] = None, agent_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    where, params = history(run_id, published=True)
    for column, value in (("cycle", cycle), ("agent_id", agent_id)):
        if value is not None:
            where += f" AND {column}=:{column}"
            params[column] = value
    return _rows(f"SELECT * FROM exposures WHERE {where} ORDER BY cycle, id", params)


def save_bulletin(run_id: str, cycle: int, place: str, content: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO bulletins VALUES (?, ?, ?, ?)",
            (run_id, cycle, place, content),
        )


def get_bulletins(run_id: str) -> List[Dict[str, Any]]:
    where, params = history(run_id)
    return _rows(f"SELECT * FROM bulletins WHERE {where} ORDER BY cycle, place", params)


# ─── Interviews and polls ────────────────────────────────────────────────────


def save_interview(**row: Any) -> Dict[str, Any]:
    row["created_at"] = now()
    with connect() as conn:
        row["id"] = conn.execute(
            f"INSERT INTO interviews ({', '.join(row)}) "
            f"VALUES ({', '.join(':' + k for k in row)})",
            row,
        ).lastrowid
    return row


def get_interviews(
    agent_id: Optional[str] = None, run_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Interviews with an agent. Without a run, those held outside any run."""
    return _rows(
        "SELECT * FROM interviews WHERE (:agent IS NULL OR agent_id=:agent) "
        "AND run_id IS :run ORDER BY id",
        {"agent": agent_id, "run": run_id},
    )


def list_interviews() -> List[Dict[str, Any]]:
    return _rows("SELECT * FROM interviews ORDER BY id")


def delete_interviews(ids: List[int]) -> None:
    with connect() as conn:
        conn.executemany("DELETE FROM interviews WHERE id=?", [(i,) for i in ids])


def save_finding(
    run_id: str, agent_id: Optional[str], question: str, evidence: Dict[str, Any]
) -> int:
    with connect() as conn:
        return conn.execute(
            "INSERT INTO findings (run_id, agent_id, question, evidence, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                run_id,
                agent_id,
                question,
                json.dumps(evidence, ensure_ascii=False),
                now(),
            ),
        ).lastrowid


def list_findings() -> List[Dict[str, Any]]:
    return _rows("SELECT * FROM findings ORDER BY id")


def delete_finding(finding_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM findings WHERE id=?", (finding_id,))


def _poll(row: Dict[str, Any]) -> Dict[str, Any]:
    row["options"] = json.loads(row["options"])
    row["audience"] = json.loads(row["audience"] or "{}")
    return row


def create_poll(poll_id: str, **row: Any) -> None:
    row |= {"id": poll_id, "status": "queued", "created_at": now()}
    for key in ("options", "audience"):
        row[key] = json.dumps(row[key], ensure_ascii=False)
    with connect() as conn:
        conn.execute(
            f"INSERT INTO polls ({', '.join(row)}) VALUES ({', '.join(':' + k for k in row)})",
            row,
        )


def update_poll(poll_id: str, **changes: Any) -> None:
    with connect() as conn:
        conn.execute(
            f"UPDATE polls SET {', '.join(k + '=:' + k for k in changes)} WHERE id=:id",
            {**changes, "id": poll_id},
        )


def get_poll(poll_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows("SELECT * FROM polls WHERE id=?", (poll_id,))
    return _poll(rows[0]) if rows else None


def list_polls() -> List[Dict[str, Any]]:
    """Polls, newest first, with how many agents have answered so far."""
    return [
        _poll(row)
        for row in _rows(
            "SELECT p.*, (SELECT COUNT(*) FROM poll_answers a WHERE a.poll_id=p.id) AS answered "
            "FROM polls p ORDER BY created_at DESC, rowid DESC"
        )
    ]


def delete_poll(poll_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM poll_answers WHERE poll_id=?", (poll_id,))
        conn.execute("DELETE FROM polls WHERE id=?", (poll_id,))


def save_poll_answer(
    poll_id: str, agent: Dict[str, Any], choice: int, reason: str
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO poll_answers VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                poll_id,
                agent["id"],
                agent["name"],
                agent["role"],
                agent["region"],
                agent.get("country"),
                choice,
                reason,
            ),
        )


def get_poll_answers(poll_id: str) -> List[Dict[str, Any]]:
    return _rows(
        "SELECT * FROM poll_answers WHERE poll_id=? ORDER BY agent_name", (poll_id,)
    )


def get_run_agent_nodes(run_id: str) -> List[Dict[str, Any]]:
    """Participants of a run, kept even after the live population changes."""
    initial = load_checkpoint(run_id, 0)
    if initial:
        return [
            {
                "agent_id": agent["id"],
                "agent_name": agent["name"],
                "agent_role": agent["role"],
                "agent_region": agent["region"],
                **{
                    field: agent.get(field)
                    for field in (
                        "country",
                        "lat",
                        "lon",
                        "age",
                        "ethnicity",
                        "personality_archetype",
                        "traits",
                    )
                },
            }
            for agent in sorted(
                initial["agents"].values(), key=lambda agent: agent["name"]
            )
        ]
    where, params = history(run_id)
    return _rows(
        f"""SELECT r.agent_id, MAX(r.agent_name) AS agent_name,
            MAX(r.agent_role) AS agent_role, MAX(r.agent_region) AS agent_region,
            a.country, a.lat, a.lon, a.age, a.ethnicity, a.personality_archetype
        FROM agent_responses r LEFT JOIN agents a ON a.id=r.agent_id
        WHERE {where} AND {ANSWERED} GROUP BY r.agent_id ORDER BY agent_name""",
        params,
    )
