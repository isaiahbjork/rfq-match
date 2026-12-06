from __future__ import annotations

import hashlib

from rfq_match.sample.generate import build

from .conftest import SAMPLE


def _digest(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_sample_set_rebuilds_byte_for_byte(tmp_path) -> None:
    build(tmp_path)
    for name in (
        "catalog.csv",
        "labels.json",
        "rfqs/rfq-001.pdf",
        "rfqs/rfq-002.xlsx",
        "rfqs/rfq-003.eml",
        "rfqs/rfq-005.pdf",
        "rfqs/rfq-008.csv",
    ):
        assert _digest(tmp_path / name) == _digest(SAMPLE / name), name


def test_labels_are_consistent(labels, catalog) -> None:
    assert len(labels) == 80
    assert {v["split"] for v in labels.values()} == {"tune", "test"}
    for v in labels.values():
        for ln in v["lines"]:
            assert all(s in catalog.by_sku for s in ln["expected"])
            assert (ln["note"] == "stocked") == bool(ln["expected"])
