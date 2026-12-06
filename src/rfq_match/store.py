"""Review decisions, in SQLite. One row per (run, document, line); the latest decision wins."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ACTIONS = ("accept", "change", "no_match", "reset")
EDITABLE = ("part_number", "description", "qty", "uom", "need_date")

SCHEMA = """
create table if not exists reviews (
  run text not null, doc_id text not null, line integer not null,
  action text not null check (action in ('accept', 'change', 'no_match')),
  sku text, edits text not null default '{}', reviewer text not null, at text not null,
  primary key (run, doc_id, line)
)"""


class ReviewError(ValueError):
    pass


class Reviews:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._db() as db:
            db.execute(SCHEMA)

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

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
        with self._db() as db:
            if action == "reset":
                db.execute("delete from reviews where run=? and doc_id=? and line=?", (run, doc_id, line))
                return {"doc_id": doc_id, "line": line, "action": "reset"}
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
            db.execute(
                "insert or replace into reviews values (:run, :doc_id, :line, :action, :sku, :edits, :reviewer, :at)",
                row,
            )
        return {**row, "edits": edits}

    def for_run(self, run: str) -> dict[tuple[str, int], dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("select * from reviews where run=?", (run,)).fetchall()
        return {(r["doc_id"], r["line"]): {**dict(r), "edits": json.loads(r["edits"])} for r in rows}
