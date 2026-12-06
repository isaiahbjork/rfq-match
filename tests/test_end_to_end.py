"""All 80 sample RFQs through both configurations. The Claude run replays its recording, so it needs no key:
any change to what the models see stops the replay, and any change to the checks shows up in these numbers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rfq_match.extract.claude import ClaudeExtractor
from rfq_match.llm import LLM
from rfq_match.match.catalog import Catalog
from rfq_match.match.confidence import Calibration
from rfq_match.match.pick import ClaudePicker, RulesPicker
from rfq_match.pipeline import RulesExtractor, Run, run
from rfq_match.report import evaluate

from .conftest import ROOT, SAMPLE


def _files(labels: dict) -> list[tuple[str, Path]]:
    return [(k, SAMPLE / v["file"]) for k, v in labels.items()]


@pytest.fixture(scope="module")
def rules_run(catalog: Catalog, labels: dict) -> Run:
    cal = Calibration.load(ROOT / "calibration" / "rules-rules.json")
    return run("rules", _files(labels), catalog, RulesExtractor(), RulesPicker(catalog), cal, SAMPLE / "ocr")


@pytest.fixture(scope="module")
def claude_run(catalog: Catalog, labels: dict) -> Run:
    llm = LLM("replay", ROOT / "recordings")
    cal = Calibration.load(ROOT / "calibration" / "haiku-sonnet.json")
    r = run(
        "claude",
        _files(labels),
        catalog,
        ClaudeExtractor(llm, "claude-haiku-5-5"),
        ClaudePicker(catalog, llm, "claude-sonnet-5-5"),
        cal,
        SAMPLE / "ocr",
    )
    r.usage = {m: u.__dict__ for m, u in llm.usage.items()}
    return r


def _total(rep: dict) -> dict:
    return rep["rows"][-1]


def test_rules_baseline(rules_run: Run, labels: dict) -> None:
    t = _total(evaluate(rules_run, labels, "test"))
    assert t["lines"] == 331
    assert t["top1"] >= 0.70 and t["auto_precision"] >= 0.99


def test_recorded_claude_run_replays_and_scores(claude_run: Run, labels: dict) -> None:
    rep = evaluate(claude_run, labels, "test")
    t = _total(rep)
    assert t["top1"] >= 0.99 and t["field_accuracy"] >= 0.98
    assert t["auto_precision"] >= 0.99 and t["auto_share"] >= 0.6
    critical = [c for c in rep["cases"] if c["critical"]]
    # the one wrong line that went straight through: a fax quantity OCR read as 400 for 100, with high confidence
    assert [(c["doc_id"], c["problems"]) for c in critical] == [("rfq-042", ["wrong qty"])]
    cost = sum(u["cost_usd"] for u in claude_run.usage.values())
    assert 1.0 < cost < 1.5  # what the recording cost, from the tapes


def test_every_auto_accepted_line_is_grounded(claude_run: Run) -> None:
    for d in claude_run.docs:
        for line in d.lines:
            if line.decision == "auto":
                assert line.pick.sku and line.extracted.grounded and not line.flags


def test_report_is_serializable(claude_run: Run, labels: dict) -> None:
    rep = evaluate(claude_run, labels, None)
    json.dumps(rep)
    assert {"rows", "cases", "usage", "calibration"} <= set(rep)
