from __future__ import annotations

import hashlib

from rfq_match.sample.generate import build

from .conftest import SAMPLE


def _digest(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_sample_set_rebuilds_byte_for_byte(tmp_path, labels) -> None:
    """Everything but the scans: rasterizing and JPEG encoding differ between platforms, so a scan rebuilds
    byte for byte only on the machine type that made it (the committed files and their OCR cache are the data)."""
    build(tmp_path)
    scans = {v["file"] for v in labels.values() if v["type"] == "scan"}
    for name in ["catalog.csv", "labels.json", *sorted(v["file"] for v in labels.values())]:
        if name not in scans:
            assert _digest(tmp_path / name) == _digest(SAMPLE / name), name


def test_labels_are_consistent(labels, catalog) -> None:
    assert len(labels) == 120
    splits = [v["split"] for v in labels.values()]
    assert (splits.count("tune"), splits.count("test"), splits.count("fresh")) == (40, 40, 40)
    assert all(v["split"] == "fresh" for k, v in labels.items() if int(k.split("-")[1]) > 80)
    for v in labels.values():
        for ln in v["lines"]:
            assert all(s in catalog.by_sku for s in ln["expected"])
            assert (ln["note"] == "stocked") == bool(ln["expected"])
