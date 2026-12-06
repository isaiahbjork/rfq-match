"""Exports with review decisions applied: a CSV of every line, and ERP-ready JSON of the decided ones.

A line's final state is the reviewer's decision when there is one, else "auto" when the pipeline
accepted it, else "pending review". Only auto-accepted and reviewer-approved lines reach the ERP file;
"no match" lines are listed for sourcing, and pending ones by line number so nothing is silently lost.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .doc import Document
from .match.catalog import Catalog
from .pipeline import LineResult, Run, order_for


def source_box(doc: Document, line_ids: list[int]) -> dict[str, Any] | None:
    lines = [doc.lines[i] for i in line_ids if 0 <= i < len(doc.lines)]
    if not lines:
        return None
    page = lines[0].page
    boxes = [ln.box for ln in lines if ln.page == page]
    unit = doc.pages[page - 1].units
    return {
        "page": page,
        "units": unit,
        "box": [
            round(min(b[0] for b in boxes), 1),
            round(min(b[1] for b in boxes), 1),
            round(max(b[2] for b in boxes), 1),
            round(max(b[3] for b in boxes), 1),
        ],
    }


def final(line: LineResult, review: dict[str, Any] | None) -> dict[str, Any]:
    """Field values, SKU and state after any review."""
    values: dict[str, Any] = {k: v.value for k, v in line.extracted.fields().items()}
    if review:
        values.update(review["edits"])
        if review["action"] == "no_match":
            return {**values, "sku": None, "state": "no match", "decided_by": review["reviewer"]}
        return {
            **values,
            "sku": review["sku"],
            "state": "accepted" if review["action"] == "accept" else "changed",
            "decided_by": review["reviewer"],
        }
    if line.decision == "auto":
        return {
            **values,
            "sku": line.pick.sku,
            "state": "auto",
            "decided_by": f"auto (confidence {line.confidence:.2f})",
        }
    return {**values, "sku": line.pick.sku, "state": "pending review", "decided_by": ""}


def to_csv_rows(run: Run, cat: Catalog, reviews: dict[tuple[str, int], dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for d in run.docs:
        for line in d.lines:
            f = final(line, reviews.get((d.doc.id, line.n)))
            it = cat.by_sku.get(f["sku"]) if f["sku"] else None
            order = order_for(f["qty"], f["uom"], cat, f["sku"]) if it else None
            rows.append(
                {
                    "rfq": d.doc.id,
                    "rfq_no": d.extraction.rfq_no or "",
                    "line": line.n,
                    "customer_part_number": f["part_number"] or "",
                    "description": f["description"] or "",
                    "qty": f["qty"],
                    "uom": f["uom"],
                    "need_date": f["need_date"] or "",
                    "sku": f["sku"] or "",
                    "mfr": it.mfr if it else "",
                    "mfr_pn": it.mfr_pn if it else "",
                    "catalog_description": it.description if it else "",
                    "order_qty": order.qty if order else "",
                    "order_uom": order.uom if order else "",
                    "order_note": order.note if order else "",
                    "confidence": line.confidence if line.confidence is not None else "",
                    "state": f["state"],
                    "decided_by": f["decided_by"],
                    "flags": "; ".join(line.flags),
                }
            )
    return rows


def to_erp(run: Run, cat: Catalog, reviews: dict[tuple[str, int], dict[str, Any]]) -> dict[str, Any]:
    quotes = []
    for d in run.docs:
        lines, unmatched, pending = [], [], []
        for line in d.lines:
            f = final(line, reviews.get((d.doc.id, line.n)))
            if f["state"] == "pending review":
                pending.append(line.n)
            elif f["state"] == "no match":
                unmatched.append(
                    {
                        "line": line.n,
                        "customer_part_number": f["part_number"],
                        "description": f["description"],
                        "qty": f["qty"],
                        "uom": f["uom"],
                        "reason": line.pick.reason,
                    }
                )
            else:
                order = order_for(f["qty"], f["uom"], cat, f["sku"])
                lines.append(
                    {
                        "line": line.n,
                        "sku": f["sku"],
                        "qty": order.qty if order else f["qty"],
                        "uom": order.uom if order else f["uom"],
                        "need_date": f["need_date"],
                        "customer_part_number": f["part_number"],
                        "customer_description": f["description"],
                        "customer_qty": f["qty"],
                        "customer_uom": f["uom"],
                        "conversion": order.note if order else "",
                        "decided_by": f["decided_by"],
                        "source": source_box(d.doc, line.extracted.source_lines),
                    }
                )
        quotes.append(
            {
                "rfq": d.doc.id,
                "rfq_no": d.extraction.rfq_no,
                "source_file": d.doc.path.rsplit("/", 1)[-1],
                "lines": lines,
                "unmatched": unmatched,
                "pending_review": pending,
            }
        )
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "run": run.name,
        "quotes": quotes,
    }
