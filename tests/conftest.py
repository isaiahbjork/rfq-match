from __future__ import annotations

import json
from pathlib import Path

import pytest

from rfq_match.match.catalog import Catalog

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample"


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return Catalog.load(SAMPLE / "catalog.csv")


@pytest.fixture(scope="session")
def labels() -> dict:
    return json.loads((SAMPLE / "labels.json").read_text(encoding="utf-8"))


def sample_file(labels: dict, doc_id: str) -> Path:
    return SAMPLE / labels[doc_id]["file"]
