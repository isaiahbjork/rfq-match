"""One RFQ end to end: ingest, extract, retrieve candidates, pick, score confidence, decide.

A line is auto-accepted only when all of these hold: there is a pick, every extracted field was found
in the source, the pick came from the candidate list, and its calibrated confidence clears the tuned
threshold. Every other line goes to review with the reasons it did not clear.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from .doc import Document
from .extract import rules
from .extract.model import ExtractedLine, Extraction
from .ingest import ingest
from .match.catalog import Catalog
from .match.confidence import Calibration
from .match.pick import LineQuery, Pick, Picker
from .match.retrieve import Candidate, _same_item, candidates, tie_group

Decision = Literal["auto", "review"]


class Extractor(Protocol):
    name: str

    def extract(self, doc: Document) -> Extraction: ...


class RulesExtractor:
    name = "rules"

    def extract(self, doc: Document) -> Extraction:
        return rules.extract(doc)


class Order(BaseModel):
    qty: int
    uom: str
    note: str = ""


class LineResult(BaseModel):
    n: int
    extracted: ExtractedLine
    candidates: list[Candidate]
    pick: Pick
    features: dict[str, float]
    confidence: float | None = None
    decision: Decision = "review"
    flags: list[str] = Field(default_factory=list)
    order: Order | None = None


class DocResult(BaseModel):
    doc: Document
    extraction: Extraction
    lines: list[LineResult]


class Run(BaseModel):
    name: str
    extractor: str
    picker: str
    created: str
    docs: list[DocResult]
    usage: dict[str, dict[str, float]] = Field(default_factory=dict)
    calibration: dict[str, object] | None = None

    @property
    def config(self) -> str:
        return config_name(self.extractor, self.picker)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> Run:
        return cls.model_validate(json.loads(path.read_text(encoding="utf-8")))


def config_name(extractor: str, picker: str) -> str:
    short = {"rules": "rules", "claude-haiku-5-5": "haiku", "claude-sonnet-5-5": "sonnet", "claude-opus-5-5": "opus"}
    return f"{short.get(extractor, extractor)}-{short.get(picker, picker)}"


def features(cat: Catalog, cands: list[Candidate], pick: Pick, line: ExtractedLine) -> dict[str, float]:
    chosen = next((c for c in cands if c.sku == pick.sku), None)
    base = {"grounded": float(line.grounded), "has_pn": float(bool(line.part_number.value))}
    if chosen is None:
        return {"pn_exact": 0.0, "pn_fuzzy": 0.0, "coverage": 0.0, "precision": 0.0, "missing_numbers": 3.0,
                "margin": 0.0, "agrees": 0.0, **base}
    item = cat.by_sku[chosen.sku]
    others = [c for c in cands if c.sku != chosen.sku and not _same_item(cat.by_sku[c.sku], item)]
    return {"pn_exact": float(chosen.pn_exact), "pn_fuzzy": chosen.pn_fuzzy, "coverage": chosen.coverage,
            "precision": chosen.precision, "missing_numbers": float(min(len(chosen.missing_numbers), 3)),
            "margin": round(chosen.score - (others[0].score if others else 0.0), 4),
            "agrees": float(chosen.sku in tie_group(cat, cands)), **base}


def order_for(qty: object, uom: object, cat: Catalog, sku: str | None) -> Order | None:
    """The quantity in the catalog's selling unit: 250 EA of a BX/100 item is 3 BX, rounded up."""
    if sku is None or not isinstance(qty, int):
        return None
    it = cat.by_sku[sku]
    if uom == it.uom or uom is None:
        return Order(qty=qty, uom=it.uom)
    if uom in ("EA", "FT") and it.pack_qty > 1:
        n = math.ceil(qty / it.pack_qty)
        exact = "" if qty % it.pack_qty == 0 else ", rounded up"
        return Order(qty=n, uom=it.uom, note=f"{qty} {uom} = {n} {it.uom} of {it.pack_qty}{exact}")
    return Order(qty=qty, uom=it.uom, note=f"asked for {qty} {uom}; sold per {it.uom}: check the quantity")


def decide(line: LineResult, cal: Calibration | None) -> None:
    flags = []
    if line.pick.sku is None:
        flags.append(f"no match: {line.pick.reason}")
    if line.pick.off_list:
        flags.append("the picker named a SKU that was not among the candidates")
    for name, fv in line.extracted.fields().items():
        if not fv.found:
            flags.append(f"{name.replace('_', ' ')} {fv.value!r} is not in the source text")
    if line.pick.sku and not line.features["agrees"]:
        flags.append("the pick is not retrieval's first choice")
    chosen = next((c for c in line.candidates if c.sku == line.pick.sku), None)
    if chosen and chosen.missing_numbers:
        flags.append(f"the item lacks {', '.join(chosen.missing_numbers)} from the line")
    if line.pick.sku and cal is None:
        flags.append("no calibration for this extractor and picker yet: run `rfq-match tune`")
    if line.pick.sku and cal is not None:
        line.confidence = round(cal.score(line.features), 4)
        if line.confidence < cal.threshold:
            flags.append(f"confidence {line.confidence:.2f} is below the auto-accept line {cal.threshold:.2f}")
    line.flags = flags
    line.decision = "auto" if not flags else "review"


def process(doc: Document, cat: Catalog, extractor: Extractor, picker: Picker, cal: Calibration | None) -> DocResult:
    ex = extractor.extract(doc)
    queries = []
    for ln in ex.lines:
        cands = candidates(cat, _s(ln.part_number.value), _s(ln.description.value))
        source = " / ".join(doc.lines[i].text for i in ln.source_lines)
        queries.append(LineQuery(ln.n, _s(ln.part_number.value), _s(ln.description.value), ln.qty.value, ln.uom.value,
                                 source, cands))
    picks = picker.pick(doc.id, queries)
    out = []
    for ln, q in zip(ex.lines, queries, strict=True):
        p = picks[ln.n]
        r = LineResult(n=ln.n, extracted=ln, candidates=q.candidates, pick=p, features=features(cat, q.candidates, p, ln),
                       order=order_for(ln.qty.value, ln.uom.value, cat, p.sku))
        decide(r, cal)
        out.append(r)
    return DocResult(doc=doc, extraction=ex, lines=out)


def _s(v: object) -> str | None:
    return None if v is None else str(v)


def run(name: str, files: list[tuple[str, Path]], cat: Catalog, extractor: Extractor, picker: Picker,
        cal: Calibration | None, ocr_cache: Path | None) -> Run:
    docs = [process(ingest(path, doc_id, ocr_cache), cat, extractor, picker, cal) for doc_id, path in files]
    return Run(name=name, extractor=extractor.name, picker=picker.name, created=datetime.now(UTC).isoformat(timespec="seconds"),
               docs=docs, calibration=cal.__dict__ if cal else None)


def recalibrate(r: Run, cal: Calibration) -> None:
    for d in r.docs:
        for line in d.lines:
            decide(line, cal)
    r.calibration = cal.__dict__
