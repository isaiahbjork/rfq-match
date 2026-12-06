from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from rfq_match.config import Settings
from rfq_match.exporter import final, to_erp
from rfq_match.match.pick import RulesPicker
from rfq_match.pipeline import RulesExtractor, run
from rfq_match.server import create_app
from rfq_match.store import ReviewError, Reviews

from .conftest import ROOT, SAMPLE


@pytest.fixture()
def settings(tmp_path, catalog, labels) -> Settings:
    s = Settings(
        sample=SAMPLE,
        recordings=ROOT / "recordings",
        calibration=ROOT / "calibration",
        workspace=tmp_path,
        extract_model="claude-haiku-5-5",
        pick_model="claude-sonnet-5-5",
        max_usd=1,
    )
    files = [(k, SAMPLE / labels[k]["file"]) for k in ("rfq-003", "rfq-004")]
    r = run("rules", files, catalog, RulesExtractor(), RulesPicker(catalog), None, SAMPLE / "ocr")
    r.save(s.run_path("rules"))
    return s


def test_review_rules(tmp_path) -> None:
    reviews = Reviews(tmp_path / "r.db")
    with pytest.raises(ReviewError, match="reviewer"):
        reviews.save("run", "d", 1, "accept", "HL-1", {}, " ")
    with pytest.raises(ReviewError, match="can be edited"):
        reviews.save("run", "d", 1, "change", "HL-1", {"price": 3}, "Dana")
    reviews.save("run", "d", 1, "change", "HL-1", {"qty": 3}, "Dana")
    reviews.save("run", "d", 1, "no_match", None, {}, "Dana")  # the latest decision wins
    assert reviews.for_run("run")[("d", 1)]["action"] == "no_match"
    reviews.save("run", "d", 1, "reset", None, {}, "Dana")
    assert reviews.for_run("run") == {}


def test_server_review_and_export(settings) -> None:
    client = TestClient(create_app(settings, "rules"))
    assert client.get("/api/config").json()["mode"] == "server"
    docs = client.get("/data/docs.json").json()
    assert {d["id"] for d in docs} == {"rfq-003", "rfq-004"}
    bundle = client.get("/data/run-rules.json").json()
    line = bundle["docs"][1]["items"][0]
    sku = line["cands"][0]["sku"]
    assert (
        client.post(
            "/api/reviews",
            json={"doc_id": "rfq-004", "line": line["n"], "action": "accept", "sku": sku, "reviewer": ""},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/reviews", json={"doc_id": "rfq-004", "line": 99, "action": "accept", "sku": sku, "reviewer": "Dana"}
        ).status_code
        == 404
    )
    ok = client.post(
        "/api/reviews",
        json={
            "doc_id": "rfq-004",
            "line": line["n"],
            "action": "change",
            "sku": sku,
            "edits": {"qty": 7},
            "reviewer": "Dana",
        },
    )
    assert ok.status_code == 200
    erp = client.get("/api/export.json").json()
    q = next(q for q in erp["quotes"] if q["rfq"] == "rfq-004")
    got = next(x for x in q["lines"] if x["line"] == line["n"])
    assert got["sku"] == sku and got["customer_qty"] == 7 and got["decided_by"] == "Dana"
    assert got["source"]["units"] == "pt" and len(got["source"]["box"]) == 4
    assert client.get("/api/export.csv").text.startswith("rfq,rfq_no,line")
    page = client.get("/pages/rfq-004-p1.webp")
    assert page.status_code == 200 and page.headers["content-type"] == "image/webp"
    assert client.get("/pages/rfq-003-p1.webp").status_code == 404  # an email has no page image


def test_pending_lines_stay_out_of_the_erp_file(settings) -> None:
    from rfq_match.match.catalog import Catalog
    from rfq_match.pipeline import Run

    r = Run.load(settings.run_path("rules"))
    erp = to_erp(r, Catalog.load(SAMPLE / "catalog.csv"), {})
    for q in erp["quotes"]:
        listed = {x["line"] for x in q["lines"]} | {x["line"] for x in q["unmatched"]} | set(q["pending_review"])
        assert listed == {ln.n for d in r.docs if d.doc.id == q["rfq"] for ln in d.lines}
    first = r.docs[0].lines[0]
    assert final(first, None)["state"] == "pending review"  # no calibration in this run: nothing is auto


def test_a_reviewer_adds_a_line_the_run_missed(settings) -> None:
    client = TestClient(create_app(settings, "rules"))
    fields = {"description": "Deep groove ball bearing 6206-2Z", "qty": 6, "uom": "EA", "part_number": "6206-2Z"}
    added = client.post(
        "/api/reviews",
        json={"doc_id": "rfq-004", "line": 0, "action": "add", "sku": None, "edits": fields, "reviewer": "Dana"},
    )
    assert added.status_code == 200
    n = added.json()["line"]
    bundle = client.get("/data/run-rules.json").json()
    assert n == max(it["n"] for it in bundle["docs"][1]["items"]) + 1  # the next number in its document
    erp = client.get("/api/export.json").json()
    q = next(q for q in erp["quotes"] if q["rfq"] == "rfq-004")
    assert any(x["line"] == n and "added by Dana" in x["reason"] for x in q["unmatched"])  # no SKU yet: to source
    assert "possibly_missed" in q
    assert [x["action"] for x in client.get("/api/log").json()] == ["add"]
