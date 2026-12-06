"""Review decisions, in SQLite.

`decision` holds the current state, one row per (run, document, line). `decision_log` keeps every
decision ever made, undo included, with who made it and when; nothing in it is updated or deleted.

A reviewer can also add a line the run never extracted ("add"): it gets the next line number in its
document, carries the fields the reviewer typed, and is exported like any decided line.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ACTIONS = ("accept", "change", "no_match", "add", "reset")
EDITABLE = ("part_number", "description", "qty", "uom", "need_date")

SCHEMA = """
create table if not exists decision (
  run text not null, doc_id text not null, line integer not null,
  action text not null check (action in ('accept', 'change', 'no_match', 'add')),
  sku text, edits text not null default '{}', reviewer text not null, at text not null,
  primary key (run, doc_id, line)
);
create table if not exists decision_log (
  id integer primary key autoincrement,
  run text not null, doc_id text not null, line integer not null,
  action text not null, sku text, edits text not null, reviewer text not null, at text not null
)"""


class ReviewError(ValueError):
    pass


class Reviews:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """One transaction: committed on success, rolled back on error, and the connection closed either way."""
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(
        self,
        run: str,
        doc_id: str,
        line: int,
        action: str,
        sku: str | None,
        edits: dict[str, Any],
        reviewer: str,
    ) -> dict[str, Any]:
        if action not in ACTIONS:
            raise ReviewError(f"action must be one of {', '.join(ACTIONS)}")
        if not reviewer.strip():
            raise ReviewError("a decision needs the reviewer's name")
        unknown = set(edits) - set(EDITABLE)
        if unknown:
            raise ReviewError(f"only {', '.join(EDITABLE)} can be edited, not {', '.join(sorted(unknown))}")
        if action in ("accept", "change") and not sku:
            raise ReviewError("accepting or changing a line needs a SKU")
        if action == "add" and (
            not (edits.get("description") or edits.get("part_number")) or not isinstance(edits.get("qty"), int)
        ):
            raise ReviewError("an added line needs a description or part number, and a whole-number quantity")
        row = {
            "run": run,
            "doc_id": doc_id,
            "line": line,
            "action": action,
            "sku": sku if action != "no_match" else None,
            "edits": json.dumps(edits, sort_keys=True),
            "reviewer": reviewer.strip(),
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        with self._db() as db:
            db.execute(
                "insert into decision_log (run, doc_id, line, action, sku, edits, reviewer, at) "
                "values (:run, :doc_id, :line, :action, :sku, :edits, :reviewer, :at)",
                row,
            )
            if action == "reset":
                db.execute("delete from decision where run=? and doc_id=? and line=?", (run, doc_id, line))
                return {"doc_id": doc_id, "line": line, "action": "reset"}
            prev = db.execute(
                "select action from decision where run=? and doc_id=? and line=?", (run, doc_id, line)
            ).fetchone()
            if prev and prev["action"] == "add" and action != "add":
                row["action"] = "add"  # an added line stays an added line when its fields or SKU change
            db.execute(
                "insert or replace into decision values (:run, :doc_id, :line, :action, :sku, :edits, :reviewer, :at)",
                row,
            )
        return {**row, "edits": edits}

    def for_run(self, run: str) -> dict[tuple[str, int], dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("select * from decision where run=?", (run,)).fetchall()
        return {(r["doc_id"], r["line"]): {**dict(r), "edits": json.loads(r["edits"])} for r in rows}

    def added(self, run: str, doc_id: str) -> list[dict[str, Any]]:
        return sorted(
            (r for (d, _), r in self.for_run(run).items() if d == doc_id and r["action"] == "add"),
            key=lambda r: int(r["line"]),
        )

    def log(self, run: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("select * from decision_log where run=? order by id", (run,)).fetchall()
        return [{**dict(r), "edits": json.loads(r["edits"])} for r in rows]
