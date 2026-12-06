"""Scores a run against labels.json: field accuracy per document type, top-1 match accuracy, and the
share of lines auto-accepted at the tuned threshold with the precision they were accepted at."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, utils

from .extract.model import ExtractedLine

FIELDS = ("part_number", "description", "qty", "uom", "need_date")
DESC_MIN = 85  # token-set similarity at which two descriptions say the same thing


def compact(s: object) -> str:
    return re.sub(r"[^0-9A-Z]", "", str(s).upper()) if s not in (None, "") else ""


def _line_text(pn: object, desc: object) -> str:
    return f"{pn or ''} {desc or ''}".lower()


def align(pred: list[ExtractedLine], gold: list[dict[str, object]]) -> list[tuple[int | None, int | None]]:
    """Pairs (pred index, gold index); unmatched sides pair with None. Greedy on text similarity."""
    scores = []
    for i, p in enumerate(pred):
        pt = _line_text(p.part_number.value, p.description.value)
        for j, g in enumerate(gold):
            s = fuzz.token_set_ratio(pt, _line_text(g["part_number"], g["description"]))
            if p.qty.value is not None and p.qty.value == g["qty"]:
                s += 10
            if abs(i - j) <= 1:
                s += 5
            scores.append((s, i, j))
    used_p: set[int] = set()
    used_g: set[int] = set()
    pairs: list[tuple[int | None, int | None]] = []
    for s, i, j in sorted(scores, reverse=True):
        if s < 60 or i in used_p or j in used_g:
            continue
        used_p.add(i)
        used_g.add(j)
        pairs.append((i, j))
    pairs += [(i, None) for i in range(len(pred)) if i not in used_p]
    pairs += [(None, j) for j in range(len(gold)) if j not in used_g]
    return pairs


def field_correct(name: str, pred: object, gold: object) -> bool:
    if name == "description":
        if not pred or not gold:
            return not pred and not gold
        return fuzz.token_set_ratio(str(pred), str(gold), processor=utils.default_process) >= DESC_MIN
    if name == "part_number":
        return compact(pred) == compact(gold)
    return pred == gold


@dataclass
class Tally:
    gold_lines: int = 0
    found_lines: int = 0
    extra_lines: int = 0
    fields_right: dict[str, int] = field(default_factory=lambda: dict.fromkeys(FIELDS, 0))

    @property
    def field_accuracy(self) -> float:
        return sum(self.fields_right.values()) / (self.gold_lines * len(FIELDS)) if self.gold_lines else 0.0

    def add(self, other: Tally) -> None:
        self.gold_lines += other.gold_lines
        self.found_lines += other.found_lines
        self.extra_lines += other.extra_lines
        for k in FIELDS:
            self.fields_right[k] += other.fields_right[k]


def part_number_read(pred_pn: object, pred_desc: object, gold_pn: object, gold_desc: object) -> bool:
    """Right, or the same part number kept in (or pulled out of) a combined description column."""
    if compact(pred_pn) == compact(gold_pn):
        return True
    if not gold_pn and pred_pn:
        return compact(pred_pn) in compact(gold_desc)
    if gold_pn and not pred_pn:
        return compact(gold_pn) in compact(pred_desc)
    return False


def score_extraction(
    pred: list[ExtractedLine], gold: list[dict[str, object]]
) -> tuple[Tally, list[tuple[int | None, int | None]]]:
    t = Tally(gold_lines=len(gold))
    pairs = align(pred, gold)
    for i, j in pairs:
        if i is None:
            continue
        if j is None:
            t.extra_lines += 1
            continue
        t.found_lines += 1
        p, g = pred[i], gold[j]
        for name, fv in p.fields().items():
            if name == "part_number":
                ok = part_number_read(fv.value, p.description.value, g["part_number"], g["description"])
            else:
                ok = field_correct(name, fv.value, g[name])
            t.fields_right[name] += ok
    return t, pairs
