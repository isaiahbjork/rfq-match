"""The JSON the review screen reads, shared by `rfq-match serve` and the static site.

docs.json holds every document's pages and positioned words (the same for every run); run-<name>.json
holds that run's line items, candidates, picks, decisions and report. Labels are included for the
sample set so the screen can show where a run was right or wrong.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from .evaluate import align
from .match.catalog import Catalog
from .pipeline import Run
from .report import evaluate

PAGE_SCALE = 1.6  # page images at 115 dpi: sharp on a laptop screen, small enough for Pages


def page_image(path: Path, index: int, rotation: float) -> bytes:
    """The page as the reader saw it (a scan straightened by the same angle), as WebP."""
    import pypdfium2 as pdfium
    from PIL import Image

    pdf = pdfium.PdfDocument(str(path))
    try:
        img = pdf[index].render(scale=PAGE_SCALE).to_pil().convert("RGB")
    finally:
        pdf.close()
    if rotation:
        img = img.rotate(rotation, resample=Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=78, method=5)
    return buf.getvalue()


def docs_bundle(run: Run, labels: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for d in run.docs:
        doc, lab = d.doc, labels.get(d.doc.id, {})
        out.append(
            {
                "id": doc.id,
                "kind": doc.kind,
                "file": Path(doc.path).name,
                "type": lab.get("type", doc.kind),
                "form": lab.get("form", doc.kind),
                "split": lab.get("split"),
                "customer": lab.get("customer"),
                "rfq_no": lab.get("rfq_no"),
                "subject": doc.subject,
                "pages": [
                    {
                        "n": p.number,
                        "w": round(p.width, 2),
                        "h": round(p.height, 2),
                        "units": p.units,
                        "img": f"pages/{doc.id}-p{p.number}.webp" if doc.kind in ("pdf", "scan") else None,
                    }
                    for p in doc.pages
                ],
                "lines": [
                    {
                        "id": ln.id,
                        "p": ln.page,
                        "q": ln.quoted,
                        "w": [
                            [w.text, round(w.x0, 1), round(w.y0, 1), round(w.x1, 1), round(w.y1, 1)]
                            + ([round(w.conf)] if w.conf is not None else [])
                            for w in ln.words
                        ],
                    }
                    for ln in doc.lines
                ],
            }
        )
    return out


def run_bundle(run: Run, cat: Catalog, labels: dict[str, Any]) -> dict[str, Any]:
    skus: set[str] = set()
    docs = []
    for d in run.docs:
        lab = labels.get(d.doc.id)
        gold = lab["lines"] if lab else []
        pairs = align([ln.extracted for ln in d.lines], gold) if lab else []
        gold_of = {i: gold[j] for i, j in pairs if i is not None and j is not None}
        items = []
        for i, ln in enumerate(d.lines):
            skus.update(c.sku for c in ln.candidates)
            g = gold_of.get(i)
            if g:
                skus.update(g["expected"])
            items.append(
                {
                    "n": ln.n,
                    "src": ln.extracted.source_lines,
                    "f": {
                        k: {"v": v.value, "r": [[r.line, r.word] for r in v.refs], "ok": v.found}
                        for k, v in ln.extracted.fields().items()
                    },
                    "cands": [
                        {
                            "sku": c.sku,
                            "score": c.score,
                            "pn": c.pn_exact,
                            "cov": c.coverage,
                            "prec": c.precision,
                            "miss": c.missing_numbers,
                        }
                        for c in ln.candidates
                    ],
                    "pick": {"sku": ln.pick.sku, "why": ln.pick.reason, "by": ln.pick.by},
                    "conf": ln.confidence,
                    "decision": ln.decision,
                    "flags": ln.flags,
                    "order": ln.order.model_dump() if ln.order else None,
                    "gold": g,
                }
            )
        missed = [g for j, g in enumerate(gold) if all(pj != j for _, pj in pairs if _ is not None)]
        docs.append(
            {"id": d.doc.id, "rfq_no": d.extraction.rfq_no, "items": items, "missed": missed, "warnings": d.warnings}
        )
    splits = {v.get("split") for k, v in labels.items() if any(d.doc.id == k for d in run.docs)}
    reports = {sp: evaluate(run, labels, sp) for sp in ("fresh", "test", "tune") if sp in splits}
    return {
        "run": {
            "name": run.name,
            "extractor": run.extractor,
            "picker": run.picker,
            "config": run.config,
            "created": run.created,
            "usage": run.usage,
            "calibration": run.calibration,
        },
        "docs": docs,
        "catalog": {
            s: [
                cat.by_sku[s].mfr,
                cat.by_sku[s].mfr_pn,
                cat.by_sku[s].description,
                cat.by_sku[s].uom,
                cat.by_sku[s].pack_qty,
            ]
            for s in sorted(skus)
            if s in cat.by_sku
        },
        "report": {**reports, "all": evaluate(run, labels, None) if labels else None},
    }
