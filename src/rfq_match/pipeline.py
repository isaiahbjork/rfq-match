"""One RFQ end to end: ingest, extract, retrieve candidates, pick, score confidence, decide.

A line is auto-accepted only when all of these hold: there is a pick; every extracted field was found
in the source exactly where it matters (a part number letter for letter, a quantity in the quantity
column); on a scan, OCR was confident of each value and a second read of the quantity agrees; the pick
came from the candidate list and is retrieval's first choice; the item lacks no size, material or finish
the line names; a part number the customer wrote is not a near miss of the item's; the customer's unit
converts to the item's without a much larger pack, and a box quantity is not the pack size written on the
line; and the calibrated confidence clears the tuned threshold. Every other line goes to review with the
reasons it did not clear. A document also lists rows that look like items but that no line was read from.
"""

from __future__ import annotations

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from .doc import Document
from .extract import rules
from .extract.model import ExtractedLine, Extraction
from .ingest import ingest_all
from .ingest.reread import Rereader
from .match.catalog import Catalog
from .match.confidence import Calibration
from .match.normalize import pn_keys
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
    pack_qty: int = 1  # pieces (or feet) in one selling unit
    asked: int | None = None  # the customer's quantity in their own unit, when it was converted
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
    checks: list[str] = Field(default_factory=list)  # flags computed from the document and catalog


class DocResult(BaseModel):
    doc: Document
    extraction: Extraction
    lines: list[LineResult]
    warnings: list[str] = Field(default_factory=list)  # document-level: rows that look like items but no line cites


class Failure(BaseModel):
    doc_id: str
    file: str
    error: str


class Run(BaseModel):
    name: str
    extractor: str
    picker: str
    created: str
    docs: list[DocResult]
    failures: list[Failure] = Field(default_factory=list)  # files that could not be read; the rest of the batch ran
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
    short = {
        "rules": "rules",
        "claude-haiku-5-5": "haiku",
        "claude-sonnet-5-5": "sonnet",
        "claude-opus-5-5": "opus",
    }
    return f"{short.get(extractor, extractor)}-{short.get(picker, picker)}"


def ocr_floor(doc: Document, line: ExtractedLine) -> float:
    """The lowest OCR confidence (0-1) among the words the part number, quantity and unit were read from;
    1.0 for text that was born digital."""
    confs = [doc.lines[r.line].words[r.word].conf for fv in (line.part_number, line.qty, line.uom) for r in fv.refs]
    known = [c for c in confs if c is not None]
    return round(min(known) / 100, 4) if known else 1.0


def features(cat: Catalog, cands: list[Candidate], pick: Pick, line: ExtractedLine, doc: Document) -> dict[str, float]:
    chosen = next((c for c in cands if c.sku == pick.sku), None)
    base = {
        "grounded": float(line.grounded),
        "has_pn": float(bool(line.part_number.value)),
        "ocr_floor": ocr_floor(doc, line),
        "pn_corrected": float(line.part_number.printed is not None),
    }
    if chosen is None:
        return {
            "pn_exact": 0.0,
            "pn_fuzzy": 0.0,
            "coverage": 0.0,
            "precision": 0.0,
            "missing_numbers": 3.0,
            "margin": 0.0,
            "agrees": 0.0,
            **base,
        }
    item = cat.by_sku[chosen.sku]
    others = [c for c in cands if c.sku != chosen.sku and not _same_item(cat.by_sku[c.sku], item)]
    return {
        "pn_exact": float(chosen.pn_exact),
        "pn_fuzzy": chosen.pn_fuzzy,
        "coverage": chosen.coverage,
        "precision": chosen.precision,
        "missing_numbers": float(min(len(chosen.missing_numbers), 3)),
        "margin": round(chosen.score - (others[0].score if others else 0.0), 4),
        "agrees": float(chosen.sku in tie_group(cat, cands)),
        **base,
    }


def order_for(qty: object, uom: object, cat: Catalog, sku: str | None) -> Order | None:
    """The quantity in the catalog's selling unit: 250 EA of a BX/100 item is 3 BX, rounded up."""
    if sku is None or not isinstance(qty, int):
        return None
    it = cat.by_sku[sku]
    if uom == it.uom or uom is None:
        return Order(qty=qty, uom=it.uom, pack_qty=it.pack_qty)
    if uom in ("EA", "FT") and it.pack_qty > 1:
        n = math.ceil(qty / it.pack_qty)
        exact = "" if qty % it.pack_qty == 0 else ", rounded up"
        note = f"{qty} {uom} = {n} {it.uom} of {it.pack_qty}{exact}"
        return Order(qty=n, uom=it.uom, pack_qty=it.pack_qty, asked=qty, note=note)
    note = f"asked for {qty} {uom}; sold per {it.uom}: check the quantity"
    return Order(qty=qty, uom=it.uom, pack_qty=it.pack_qty, note=note)


OCR_UNSURE = 60  # Tesseract confidence below which a value read from a scan is checked by a person


def unsure_fields(doc: Document, line: ExtractedLine) -> list[str]:
    out = []
    for name, fv in line.fields().items():
        confs = [doc.lines[r.line].words[r.word].conf for r in fv.refs]
        low = [c for c in confs if c is not None and c < OCR_UNSURE]
        if low:
            out.append(f"OCR is unsure of the {name.replace('_', ' ')} (confidence {min(low):.0f})")
    return out


PN_NEAR_MISS = 50  # a written part number this similar to the picked item's, but not equal, is probably misread


def corrected_part_number(line: ExtractedLine) -> list[str]:
    """The model wrote a part number the page only nearly contains: it corrected an OCR misread, or
    misread it. Either way the printed text is not proof, so a person compares."""
    pn = line.part_number
    if pn.printed is None:
        return []
    return [f"the model corrected the part number: the page reads {pn.printed!r}, the model wrote {pn.value!r}"]


def part_number_conflict(cat: Catalog, written: str | None, sku: str | None) -> list[str]:
    """'600322' next to a pick of 6003ZZ: OCR turned ZZ into 22, or the pick is a neighbor. Either way, look.
    A dissimilar number is usually the customer's own item number and is not flagged."""
    if not written or not sku:
        return []
    it = cat.by_sku[sku]
    item_keys = set().union(*(pn_keys(p) for p in [it.mfr_pn, it.sku, *it.alt_pns]))
    line_keys = pn_keys(written)
    if not line_keys or line_keys & item_keys:
        return []
    best = max(fuzz.ratio(a, b) for a in line_keys for b in item_keys)
    return [f"part number {written} is close to {it.mfr_pn} but not the same"] if best >= PN_NEAR_MISS else []


def pack_overshoot(order: Order | None) -> list[str]:
    """200 FT asked, one 500 FT roll sold: the unit converts, but it is not what the customer meant."""
    if order is None or order.asked is None or order.asked <= 0:
        return []
    if order.qty == 1 and order.pack_qty > 1.25 * order.asked:
        return [f"the pack is much larger than asked: {order.note}"]
    return []


PACK_SIZE = re.compile(
    r"\b(?:box|bx|pack|pk|pkg|case|bag|roll|tube)\s*(?:of|/)\s*(\d[\d,]*)"
    r"|\b(\d[\d,]*)\s*(?:/|per)\s*(?:box|bx|pack|pk|pkg|case|bag)\b"
    r"|\b(\d[\d,]*)\s*(?:pcs|pc|ct|count)\b",
    re.I,
)


def qty_is_pack_size(doc: Document, line: ExtractedLine) -> list[str]:
    """'100 x Nitrile gloves, box of 100' read as 100 BX is a hundred-fold over-order. When a box or pack
    quantity equals a pack size written on the line itself, a person decides which one was meant."""
    qty, uom = line.qty.value, line.uom.value
    if uom not in ("BX", "PK") or not isinstance(qty, int) or qty < 2:
        return []
    text = " ".join(doc.lines[i].text for i in line.source_lines)
    sizes = {int(g.replace(",", "")) for m in PACK_SIZE.finditer(text) for g in m.groups() if g}
    if qty not in sizes:
        return []
    return [f"the quantity {qty} {uom} equals the pack size on the line: {qty} pieces, or {qty} packs?"]


def second_read(rr: Rereader | None, doc: Document, line: ExtractedLine) -> list[str]:
    """On a scan, the quantity's box read again twice (see ingest/reread.py); flagged when neither agrees."""
    q = line.qty
    if rr is None or not isinstance(q.value, int) or not q.refs:
        return []
    tl = doc.lines[q.refs[0].line]
    w = tl.words[q.refs[0].word]
    if w.conf is None:
        return []
    reads = rr.read(tl.page, (w.x0, w.y0, w.x1, w.y1))
    if any(r and int(r) == q.value for r in reads):
        return []
    other = next((r for r in reads if r), None)
    if other:
        return [f"a second OCR read of the quantity says {int(other)}, not {q.value}"]
    return [f"a second OCR read could not confirm the quantity {q.value}"]


def decide(line: LineResult, cal: Calibration | None) -> None:
    flags = list(line.checks)
    if line.pick.sku is None:
        flags.append(f"no match: {line.pick.reason}")
    if line.pick.off_list:
        flags.append("the picker named a SKU that was not among the candidates")
    for name, fv in line.extracted.fields().items():
        if not fv.found:
            flags.append(f"{name.replace('_', ' ')} {fv.value!r} is not in the source text")
    if line.pick.sku and not line.features["agrees"]:
        flags.append("the pick is not retrieval's first choice")
    if line.order and line.order.note.startswith("asked for"):
        flags.append(f"the unit does not convert: {line.order.note}")
    chosen = next((c for c in line.candidates if c.sku == line.pick.sku), None)
    if chosen and (chosen.missing_numbers or chosen.missing_specs):
        flags.append(f"the item lacks {', '.join(chosen.missing_numbers + chosen.missing_specs)} from the line")
    if line.pick.sku and cal is None:
        flags.append("no calibration for this extractor and picker yet: run `rfq-match tune`")
    if line.pick.sku and cal is not None:
        line.confidence = round(cal.score(line.features), 4)
        if line.confidence < cal.threshold:
            flags.append(f"confidence {line.confidence:.2f} is below the auto-accept line {cal.threshold:.2f}")
    line.flags = flags
    line.decision = "auto" if not flags else "review"


def process(
    doc: Document,
    cat: Catalog,
    extractor: Extractor,
    picker: Picker,
    cal: Calibration | None,
    ocr_cache: Path | None = None,
) -> DocResult:
    ex = extractor.extract(doc)
    rr = Rereader(Path(doc.path), {p.number: p.rotation for p in doc.pages}, ocr_cache) if doc.kind == "scan" else None
    queries = []
    for ln in ex.lines:
        cands = candidates(cat, _s(ln.part_number.value), _s(ln.description.value))
        source = " / ".join(doc.lines[i].text for i in ln.source_lines)
        queries.append(
            LineQuery(
                ln.n,
                _s(ln.part_number.value),
                _s(ln.description.value),
                ln.qty.value,
                ln.uom.value,
                source,
                cands,
            )
        )
    picks = picker.pick(doc.id, queries)
    out = []
    for ln, q in zip(ex.lines, queries, strict=True):
        p = picks[ln.n]
        order = order_for(ln.qty.value, ln.uom.value, cat, p.sku)
        checks = (
            unsure_fields(doc, ln)
            + corrected_part_number(ln)
            + part_number_conflict(cat, ln.part_number.printed or _s(ln.part_number.value), p.sku)
            + pack_overshoot(order)
            + qty_is_pack_size(doc, ln)
            + second_read(rr, doc, ln)
        )
        r = LineResult(
            n=ln.n,
            extracted=ln,
            candidates=q.candidates,
            pick=p,
            features=features(cat, q.candidates, p, ln, doc),
            order=order,
            checks=checks,
        )
        decide(r, cal)
        out.append(r)
    if rr:
        rr.save()
    return DocResult(doc=doc, extraction=ex, lines=out, warnings=uncited_rows(doc, ex))


def uncited_rows(doc: Document, ex: Extraction) -> list[str]:
    """Recall, without labels: rows the rules reader takes for items (a table row with a quantity, an
    email line like '4 ea 6205-2RS') that no extracted line cites. A model that skips a row is the
    one error that leaves nothing on the review screen, so the document says so instead."""
    if ex.extractor == "rules":
        return []
    cited = {i for ln in ex.lines for i in ln.source_lines}
    out = []
    for r in rules.extract(doc).lines:
        if cited.isdisjoint(r.source_lines):
            text = " / ".join(doc.lines[i].text for i in r.source_lines)
            out.append(f"L{r.source_lines[0]} looks like an item no line was read from: {text[:90]}")
    return out


def _s(v: object) -> str | None:
    return None if v is None else str(v)


def run(
    name: str,
    files: list[tuple[str, Path]],
    cat: Catalog,
    extractor: Extractor,
    picker: Picker,
    cal: Calibration | None,
    ocr_cache: Path | None,
    workers: int = 1,
    attach_dir: Path | None = None,
) -> Run:
    """Documents are independent; with a model in the loop, `workers` > 1 runs them in parallel threads.
    An email's readable attachments are processed as documents of their own, right after it."""

    def one(item: tuple[str, Path]) -> tuple[list[DocResult], list[Failure]]:
        try:
            docs = ingest_all(item[1], item[0], ocr_cache, attach_dir)
        except Exception as e:  # a corrupt or unreadable file is recorded and the batch goes on
            return [], [Failure(doc_id=item[0], file=item[1].name, error=f"{type(e).__name__}: {e}")]
        return [process(doc, cat, extractor, picker, cal, ocr_cache) for doc in docs], []

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, files))
    else:
        results = [one(f) for f in files]
    docs = [d for ds, _ in results for d in ds]
    failures = [f for _, fs in results for f in fs]
    return Run(
        name=name,
        extractor=extractor.name,
        picker=picker.name,
        created=datetime.now(UTC).isoformat(timespec="seconds"),
        docs=docs,
        failures=failures,
        calibration=cal.__dict__ if cal else None,
    )


def recalibrate(r: Run, cal: Calibration) -> None:
    for d in r.docs:
        for line in d.lines:
            decide(line, cal)
    r.calibration = cal.__dict__
