"""The accuracy report: a run scored against labels.json, by document type, plus every miss.

Numbers per document type (PDF form, scan, spreadsheet/CSV, email):
- field accuracy: part number, description, quantity, unit and need-by date, over every labeled line
  (a missed line counts as five wrong fields);
- top-1 match: the line's pick is a correct SKU, or "no match" when Harbor Line doesn't stock it;
- auto-accepted: the share of labeled lines that went straight through, and how many of those were right
  (the right item, quantity and unit: what would reach the quote), with a 95% Wilson interval.
Splits: "tune" fits the confidence model, "test" is the first batch's held-out half, and "fresh" is a
second batch generated after the code was frozen and run once.
Every labeled line that is wrong anywhere becomes a case on the "bad reads" page.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .evaluate import FIELDS, Tally, field_correct, part_number_read, score_extraction
from .pipeline import LineResult, Run

TYPES = ("pdf", "scan", "sheet", "email")
TYPE_NAMES = {
    "pdf": "PDF forms",
    "scan": "Scanned PDFs",
    "sheet": "Spreadsheets and CSV",
    "email": "Emails",
    "all": "All",
}


@dataclass
class MatchTally:
    lines: int = 0
    correct: int = 0
    unstocked: int = 0
    unstocked_correct: int = 0
    auto: int = 0
    auto_correct: int = 0

    def add(self, o: MatchTally) -> None:
        for k in asdict(self):
            setattr(self, k, getattr(self, k) + getattr(o, k))


@dataclass
class Case:
    doc_id: str
    doc_type: str
    form: str
    problems: list[str]
    critical: bool  # auto-accepted and wrong: the failure that costs money
    gold: dict[str, Any] | None
    pred: dict[str, Any] | None
    source_lines: list[int] = field(default_factory=list)


def _pred_view(r: LineResult) -> dict[str, Any]:
    return {
        "n": r.n,
        **{k: v.value for k, v in r.extracted.fields().items()},
        "not_found": [k for k, v in r.extracted.fields().items() if not v.found],
        "sku": r.pick.sku,
        "reason": r.pick.reason,
        "decision": r.decision,
        "confidence": r.confidence,
        "flags": r.flags,
    }


def evaluate(run: Run, labels: dict[str, Any], split: str | None) -> dict[str, Any]:
    ext: dict[str, Tally] = {t: Tally() for t in TYPES}
    mat: dict[str, MatchTally] = {t: MatchTally() for t in TYPES}
    docs: dict[str, int] = dict.fromkeys(TYPES, 0)
    cases: list[Case] = []
    for d in run.docs:
        lab = labels.get(d.doc.id)
        if lab is None or (split and lab["split"] != split):
            continue
        t = lab["type"]
        docs[t] += 1
        gold = lab["lines"]
        tally, pairs = score_extraction([r.extracted for r in d.lines], gold)
        ext[t].add(tally)
        m = MatchTally(lines=len(gold))
        for i, j in pairs:
            r = d.lines[i] if i is not None else None
            g = gold[j] if j is not None else None
            problems: list[str] = []
            right = False
            if r is None and g is not None:
                problems.append("missed line")
            elif r is not None and g is None:
                problems.append("extra line")
            elif r is not None and g is not None:
                fv = r.extracted.fields()
                if not part_number_read(
                    fv["part_number"].value, fv["description"].value, g["part_number"], g["description"]
                ):
                    problems.append("wrong part number")
                problems += [
                    f"wrong {f.replace('_', ' ')}" for f in FIELDS[1:] if not field_correct(f, fv[f].value, g[f])
                ]
                expected = set(g["expected"])
                right = (r.pick.sku in expected) if expected else r.pick.sku is None
                if not right:
                    problems.append(
                        "wrong match"
                        if expected and r.pick.sku
                        else "missed match"
                        if expected
                        else "matched an item we don't stock"
                    )
            # an auto-accepted line goes straight onto the quote: it is right only if the item, the quantity
            # and the unit all are (a description or part number read differently doesn't change the order)
            order_right = (
                right
                and g is not None
                and r is not None
                and all(field_correct(f, r.extracted.fields()[f].value, g[f]) for f in ("qty", "uom"))
            )
            if g is not None:
                m.correct += right
                if not g["expected"]:
                    m.unstocked += 1
                    m.unstocked_correct += right
            if r is not None and r.decision == "auto":
                m.auto += 1
                m.auto_correct += order_right
            if problems:
                cases.append(
                    Case(
                        d.doc.id,
                        t,
                        lab["form"],
                        problems,
                        bool(r and r.decision == "auto" and not order_right),
                        g,
                        _pred_view(r) if r else None,
                        r.extracted.source_lines if r else [],
                    )
                )
        mat[t].add(m)
    total_ext, total_mat = Tally(), MatchTally()
    for t in TYPES:
        total_ext.add(ext[t])
        total_mat.add(mat[t])
    rows = []
    for key, e, mt, n in [
        *((t, ext[t], mat[t], docs[t]) for t in TYPES),
        ("all", total_ext, total_mat, sum(docs.values())),
    ]:
        rows.append(
            {
                "type": key,
                "name": TYPE_NAMES[key],
                "documents": n,
                "lines": e.gold_lines,
                "lines_found": e.found_lines,
                "extra_lines": e.extra_lines,
                "field_accuracy": round(e.field_accuracy, 4),
                "fields": {f: round(e.fields_right[f] / e.gold_lines, 4) if e.gold_lines else 0.0 for f in FIELDS},
                "top1": round(mt.correct / mt.lines, 4) if mt.lines else 0.0,
                "unstocked": mt.unstocked,
                "unstocked_correct": mt.unstocked_correct,
                "auto_share": round(mt.auto / mt.lines, 4) if mt.lines else 0.0,
                "auto": mt.auto,
                "auto_correct": mt.auto_correct,
                "auto_precision": round(mt.auto_correct / mt.auto, 4) if mt.auto else None,
                "auto_ci": wilson(mt.auto_correct, mt.auto),
            }
        )
    return {
        "run": run.name,
        "config": run.config,
        "extractor": run.extractor,
        "picker": run.picker,
        "split": split or "all",
        "rows": rows,
        "usage": run.usage,
        "calibration": run.calibration,
        "cases": [asdict(c) for c in sorted(cases, key=lambda c: (not c.critical, c.doc_id))],
    }


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% interval for a proportion k/n. 218 of 218 right is not "100%": it is at least about 98.3%."""
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def markdown(rep: dict[str, Any]) -> str:
    head = (
        "| Documents | RFQs | Lines | Field accuracy | Top-1 match | Auto-accepted | Correct when auto-accepted |\n"
        "|---|---:|---:|---:|---:|---:|---:|"
    )
    body = []
    for r in rep["rows"]:
        name = f"**{r['name']}**" if r["type"] == "all" else r["name"]
        auto = f"{r['auto_correct']}/{r['auto']}" if r["auto"] else "n/a"
        body.append(
            f"| {name} | {r['documents']} | {r['lines']} | {pct(r['field_accuracy'])} | {pct(r['top1'])} | "
            f"{pct(r['auto_share'])} | {auto} |"
        )
    total = rep["rows"][-1]
    note = ""
    if total["auto_ci"]:
        lo, hi = total["auto_ci"]
        note = f"\n\nCorrect when auto-accepted, 95% interval: {pct(lo)} to {pct(hi)}."
    return head + "\n" + "\n".join(body) + note
