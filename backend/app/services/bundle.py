"""A study in one file: a run, all its branches and everything recorded in them."""

from __future__ import annotations

import base64
import gzip
import io
import json
import math
import sqlite3
import uuid
import zlib
from pathlib import Path
from typing import Any

from app import config
from app.services.search import reload_index_from_db
from app.simulation import db
from app.simulation.executor import new_mind
from app.simulation.orchestrator import check_conditions, check_schedule

FORMAT = "zell-study"
MAX_BYTES = (
    400 * 1024 * 1024
)  # After decompression. Stops a small file from filling memory.
SAMPLE = Path(__file__).parents[1] / "data" / "sample.zell"

TABLES = (
    "agent_responses",
    "agent_relationships",
    "exposures",
    "bulletins",
    "interviews",
    "findings",
    "polls",
    "poll_answers",
)


KINDS = {"INTEGER": int, "REAL": (int, float), "BLOB": bytes}  # Others hold text.
# What each column that holds JSON has to contain.
SHAPES: dict[str, Any] = {
    "schedule": lambda v: check_schedule(v, 1, config.MAX_CYCLES),
    "conditions": check_conditions,
    "options": lambda v: [str.strip(option) for option in v],
    "audience": dict,
    "evidence": dict,
}
ENDED = ("completed", "stopped", "failed", "interrupted")


class BundleError(ValueError):
    """The file isn't a study ZELL can read."""


def root_of(run_id: str) -> str:
    run = db.get_simulation_run(run_id)
    while run and run["parent_run_id"]:
        parent = db.get_simulation_run(run["parent_run_id"])
        if not parent:
            break
        run = parent
    if not run:
        raise db.NotFound("Run not found.")
    return run["run_id"]


def pack(run_id: str) -> bytes:
    """Everything recorded in a run's whole family, compressed."""
    root = root_of(run_id)
    ids = [root, *db.descendants(root)]
    marks = ",".join("?" * len(ids))
    tables: dict[str, list[dict[str, Any]]] = {}
    with db.connect() as conn:
        runs = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM simulation_runs WHERE run_id IN ({marks}) ORDER BY rowid",
                ids,
            )
        ]
        for table in TABLES:
            where = (
                f"poll_id IN (SELECT id FROM polls WHERE run_id IN ({marks}))"
                if table == "poll_answers"
                else f"run_id IN ({marks})"
            )
            tables[table] = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM {table} WHERE {where} ORDER BY rowid", ids
                )
            ]
        tables["checkpoints"] = [
            {
                "run_id": r["run_id"],
                "cycle": r["cycle"],
                "state": base64.b64encode(r["state"]).decode(),
            }
            for r in conn.execute(
                f"SELECT * FROM checkpoints WHERE run_id IN ({marks}) ORDER BY rowid",
                ids,
            )
        ]
    body = {
        "format": FORMAT,
        "version": 1,
        "exported_at": db.now(),
        "runs": runs,
        "tables": tables,
    }
    return gzip.compress(json.dumps(body, ensure_ascii=False).encode(), mtime=0)


def _read(data: bytes) -> dict[str, Any]:
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as handle:
            text = handle.read(MAX_BYTES + 1)
        if len(text) > MAX_BYTES:
            raise BundleError("This study is too large to open.")
        body = json.loads(text)
    except BundleError:
        raise
    except (OSError, EOFError, ValueError, zlib.error):
        raise BundleError("This isn't a ZELL study file.") from None
    if (
        not isinstance(body, dict)
        or body.get("format") != FORMAT
        or not isinstance(body.get("runs"), list)
        or not isinstance(body.get("tables"), dict)
        or not body["runs"]
    ):
        raise BundleError("This isn't a ZELL study file.")
    if body.get("version") != 1:
        raise BundleError("This study was saved by a newer version of ZELL.")
    return body


def _state(text: Any) -> bytes:
    """Decode a checkpoint and check the parts the engine relies on."""
    try:
        raw = zlib.decompressobj().decompress(base64.b64decode(text), MAX_BYTES)
        state = json.loads(raw)
        minds = state["minds"]
        shape = new_mind()
        for mind in minds.values():
            if not all(
                isinstance(mind[k], (type(v), type(None)))
                for k, v in shape.items()
                if v is not None
            ):
                raise ValueError
        if "agents" in state:
            if not all(
                isinstance(a["name"], str) and a["id"] == i
                for i, a in state["agents"].items()
            ) or not set(state["ties"]) <= set(state["agents"]):
                raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError, zlib.error):
        raise BundleError("A saved state in this study is damaged.") from None
    return zlib.compress(raw)


def _checked(row: dict[str, Any], types: dict[str, str]) -> dict[str, Any]:
    """SQLite keeps whatever it is given, and one bad value would fail every later read."""
    out = dict(row)
    for name, value in row.items():
        if value is None:
            continue
        if not isinstance(value, KINDS.get(types[name], str)):
            raise ValueError(name)
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(name)
        if name.endswith(("cycle", "cycles")) and not 0 <= value <= config.MAX_CYCLES:
            raise ValueError(name)
        if name in SHAPES:
            content = SHAPES[name](json.loads(value))
            out[name] = json.dumps(content, ensure_ascii=False, allow_nan=False)
    return out


def unpack(data: bytes) -> dict[str, Any]:
    """Add a study. Returns its runs, or the existing ones if it is already here."""
    body = _read(data)
    try:
        old_ids = [str(r["run_id"]) for r in body["runs"]]
    except (KeyError, TypeError):
        raise BundleError("This study is missing its runs.") from None
    present = {r["run_id"] for r in db.list_simulation_runs()}
    if set(old_ids) <= present:
        return {"run_id": old_ids[0], "runs": len(old_ids), "existing": True}
    # Keep the original IDs when they are free, so citations still match.
    fresh = not present & set(old_ids)
    ids = {i: i if fresh else str(uuid.uuid4()) for i in old_ids}
    studies: dict[Any, str] = {}
    polls: dict[Any, str] = {}

    def insert(conn: Any, table: str, row: Any) -> None:
        if not isinstance(row, dict):
            raise BundleError("This study contains unreadable records.")
        row = {k: v for k, v in row.items() if k in columns[table]}
        if table == "poll_answers":
            row["poll_id"] = polls[row["poll_id"]]
        else:
            row["run_id"] = ids[row["run_id"]]
        if table == "polls":
            polls[row["id"]] = row["id"] = str(uuid.uuid4())
        elif table != "simulation_runs":
            row.pop("id", None)
        if "status" in columns[table] and row.get("status") not in ENDED:
            row["status"] = "interrupted"  # Nothing is working on it here.
        row = _checked(row, columns[table])
        conn.execute(
            f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            list(row.values()),
        )

    with db.connect() as conn:
        columns = {
            table: {
                r["name"]: r["type"]
                for r in conn.execute(f"PRAGMA table_info({table})")
            }
            for table in ("simulation_runs", "checkpoints", *TABLES)
        }
        earlier: dict[Any, str] = {}
        try:
            for run in body["runs"]:
                run = dict(run)
                parent = run.get("parent_run_id")
                # Branches follow what they came from, so no run can be its own ancestor.
                run["parent_run_id"] = earlier[parent] if parent else None
                earlier[run["run_id"]] = ids[run["run_id"]]
                if not fresh:  # A copy is not another group of people.
                    run["repeat_of"] = None
                if study := run.get("study_id"):
                    run["study_id"] = studies.setdefault(
                        study, study if fresh else str(uuid.uuid4())
                    )
                if None in (run["year"], run["agent_count"]) or (
                    parent and run["fork_cycle"] is None
                ):
                    raise ValueError("A run lacks what every view needs.")
                if int(run["cycles"]) > config.MAX_CYCLES:
                    raise BundleError(
                        "This study runs for more cycles than this server allows."
                    )
                insert(conn, "simulation_runs", run)
            for table in TABLES:
                for row in body["tables"].get(table) or []:
                    insert(conn, table, row)
            for row in body["tables"].get("checkpoints") or []:
                insert(conn, "checkpoints", {**row, "state": _state(row["state"])})
            conn.execute(
                f"""INSERT INTO search_index (run_id, response_id, agent_id, text_content)
                SELECT run_id, id, agent_id, TRIM(COALESCE(thoughts,'') || ' ' ||
                    COALESCE(action,'') || ' ' || COALESCE(plan,'') || ' ' || COALESCE(said,'')
                    || ' ' || COALESCE(migration_intent,'') || ' ' || COALESCE(trust_shift,''))
                FROM agent_responses WHERE run_id IN ({",".join("?" * len(ids))})""",
                list(ids.values()),
            )
        except BundleError:
            raise
        except (
            ArithmeticError,
            AttributeError,
            LookupError,
            TypeError,
            ValueError,
            sqlite3.IntegrityError,
        ):
            raise BundleError("This study contains unreadable records.") from None
    reload_index_from_db()
    return {"run_id": ids[old_ids[0]], "runs": len(ids), "existing": False}
