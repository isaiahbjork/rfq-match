"""`rfq-match serve`: the review screen on localhost, with decisions saved to SQLite.

It binds to 127.0.0.1 and has no accounts: each decision carries the name the reviewer types. Put it
behind your own sign-in before anyone else uses it.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .bundle import docs_bundle, page_image, run_bundle
from .config import Settings
from .exporter import to_csv_rows, to_erp
from .match.catalog import Catalog
from .pipeline import Run
from .store import ReviewError, Reviews

STATIC = Path(__file__).parent / "review"


class Decision(BaseModel):
    doc_id: str
    line: int
    action: str
    sku: str | None = None
    edits: dict[str, Any] = {}
    reviewer: str


def create_app(s: Settings, run_name: str) -> FastAPI:
    run = Run.load(s.run_path(run_name))
    cat = Catalog.load(s.sample / "catalog.csv")
    labels_path = s.sample / "labels.json"
    labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.exists() else {}
    labels = {k: v for k, v in labels.items() if any(d.doc.id == k for d in run.docs)}
    reviews = Reviews(s.workspace / "review.db")
    docs = {d.doc.id: d.doc for d in run.docs}
    app = FastAPI(title="rfq-match review", docs_url=None, redoc_url=None)

    @app.get("/api/config")
    def config() -> dict[str, Any]:
        return {"mode": "server", "runs": [run_name]}

    @app.get("/data/docs.json")
    def docs_json() -> JSONResponse:
        return JSONResponse(docs_bundle(run, labels))

    @app.get(f"/data/run-{run_name}.json")
    def run_json() -> JSONResponse:
        return JSONResponse(run_bundle(run, cat, labels))

    @app.get("/api/reviews")
    def list_reviews() -> list[dict[str, Any]]:
        return list(reviews.for_run(run_name).values())

    @app.get("/api/log")
    def decision_log() -> list[dict[str, Any]]:
        return reviews.log(run_name)

    @app.post("/api/reviews")
    def decide(d: Decision) -> dict[str, Any]:
        result = next((d2 for d2 in run.docs if d2.doc.id == d.doc_id), None)
        if result is None:
            raise HTTPException(404, f"no document {d.doc_id} in this run")
        added = {r["line"] for r in reviews.added(run_name, d.doc_id)}
        line = d.line
        if d.action == "add":  # a line the run missed: the next free number in its document
            line = max({ln.n for ln in result.lines} | added, default=0) + 1
        elif not any(ln.n == line for ln in result.lines) and line not in added:
            raise HTTPException(404, f"no line {line} in {d.doc_id}")
        if d.sku and d.sku not in cat.by_sku:
            raise HTTPException(422, f"{d.sku} is not in the catalog")
        try:
            return reviews.save(run_name, d.doc_id, line, d.action, d.sku, d.edits, d.reviewer)
        except ReviewError as e:
            raise HTTPException(422, str(e)) from e

    @app.get("/pages/{name}")
    def page(name: str) -> Response:
        stem = name.removesuffix(".webp")
        doc_id, _, p = stem.rpartition("-p")
        doc = docs.get(doc_id)
        if doc is None or not p.isdigit() or not 1 <= int(p) <= len(doc.pages) or doc.kind not in ("pdf", "scan"):
            raise HTTPException(404)
        return Response(page_image(Path(doc.path), int(p) - 1, doc.pages[int(p) - 1].rotation), media_type="image/webp")

    @app.get("/api/export.csv")
    def export_csv() -> Response:
        rows = to_csv_rows(run, cat, reviews.for_run(run_name))
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
        return Response(
            buf.getvalue(),
            media_type="text/csv",
            headers={"content-disposition": f'attachment; filename="{run_name}-lines.csv"'},
        )

    @app.get("/api/export.json")
    def export_json() -> JSONResponse:
        return JSONResponse(
            to_erp(run, cat, reviews.for_run(run_name)),
            headers={"content-disposition": f'attachment; filename="{run_name}-erp.json"'},
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/", StaticFiles(directory=STATIC), name="static")
    return app
