"""Find an extracted value among the words of its cited source lines.

This is the check that keeps a model honest: a part number, quantity or date the source does not
contain is marked `found=False` and the line goes to a person, however confident the match looks.

Descriptions tolerate OCR noise (a value the model corrected from '4/2"' to '1/2"' still lands on its
words). Part numbers do not: one that only nearly matches the page is located but keeps the printed
text in `printed`, and the pipeline sends the line to review ("the model corrected the part number").
Quantities must be a whole word equal to the value and, when the table has a quantity column, sit in it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

from rapidfuzz import fuzz

from ..doc import Document, Word
from .model import FieldValue, Ref, normalize_uom

NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twelve": 12,
    "dozen": 12,
    "twenty": 20,
}


def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", s.lower())


def _flat(doc: Document, line_ids: list[int]) -> list[tuple[int, int, str]]:
    return [
        (lid, i, w.text)
        for lid in sorted(set(line_ids))
        if 0 <= lid < len(doc.lines)
        for i, w in enumerate(doc.lines[lid].words)
    ]


def locate_text(
    doc: Document, value: str | None, line_ids: list[int], min_score: float = 85, exact: bool = False
) -> FieldValue:
    """`exact=True` (part numbers): a near match is still located, with the page's text kept in `printed`."""
    if not value:
        return FieldValue(value=None)
    target = _norm(value)
    words = _flat(doc, line_ids)
    if not target or not words:
        return FieldValue(value=value, found=False)
    joined, owner = "", []
    for k, (_, _, text) in enumerate(words):
        t = _norm(text)
        joined += t
        owner += [k] * len(t)
    start = joined.find(target)
    if exact:  # a part number must cover whole words: '6205' inside '6205-2RS' is a near match, not a match
        while start >= 0 and not _whole_words(owner, start, start + len(target)):
            start = joined.find(target, start + 1)
    if start >= 0:
        span = range(owner[start], owner[start + len(target) - 1] + 1)
    else:
        al = fuzz.partial_ratio_alignment(target, joined)
        if al is None or al.score < min_score or al.dest_end <= al.dest_start:
            return FieldValue(value=value, found=False)
        span = range(owner[al.dest_start], owner[al.dest_end - 1] + 1)
        if exact:
            printed = " ".join(words[k][2] for k in span)
            return FieldValue(
                value=value, refs=[Ref(line=words[k][0], word=words[k][1]) for k in span], printed=printed
            )
    return FieldValue(value=value, refs=[Ref(line=words[k][0], word=words[k][1]) for k in span])


def _whole_words(owner: list[int], start: int, end: int) -> bool:
    """The characters [start, end) of the joined text begin at a word's first character and end at a word's last."""
    return (start == 0 or owner[start - 1] != owner[start]) and (end == len(owner) or owner[end] != owner[end - 1])


def _as_int(text: str) -> int | None:
    t = text.strip("()[],.:;*").replace(",", "")
    if t.lower() in NUMBER_WORDS:
        return NUMBER_WORDS[t.lower()]
    m = re.fullmatch(r"[xX]?(\d+)(?:\.0+)?[xX]?", t)  # 12, x12, 12x, 12.0
    return int(m.group(1)) if m else None


def locate_qty(
    doc: Document, value: int | None, line_ids: list[int], in_qty_column: Callable[[Word], bool] | None = None
) -> FieldValue:
    """A word on the cited lines equal to the value. With a table header, only words in its quantity
    column count, so a line number or a size equal to the quantity does not ground it. Without one
    (emails), a number next to a unit word is preferred over any other."""
    if value is None:
        return FieldValue(value=None)
    flat = _flat(doc, line_ids)
    hits = [k for k, (lid, i, text) in enumerate(flat) if _as_int(text) == value]
    if in_qty_column is not None:
        hits = [k for k in hits if in_qty_column(doc.lines[flat[k][0]].words[flat[k][1]])]
    if not hits:
        return FieldValue(value=value, found=False)

    def next_to_unit(k: int) -> bool:
        return any(0 <= j < len(flat) and normalize_uom(flat[j][2]) for j in (k - 1, k + 1))

    k = next((k for k in hits if next_to_unit(k)), hits[0])
    return FieldValue(value=value, refs=[Ref(line=flat[k][0], word=flat[k][1])])


def locate_uom(doc: Document, value: str | None, line_ids: list[int]) -> FieldValue:
    if value is None:
        return FieldValue(value=None)
    for lid, i, text in _flat(doc, line_ids):
        if normalize_uom(text) == value:
            return FieldValue(value=value, refs=[Ref(line=lid, word=i)])
    # a unit is often implied ("(4) bearings" means each), but not when the line names another unit
    named = any(normalize_uom(text) for _, _, text in _flat(doc, line_ids))
    return FieldValue(value=value, found=value == "EA" and not named)


def date_renderings(d: date) -> list[str]:
    m, dd, y = d.month, d.day, d.year
    return [
        f"{m}/{dd}/{y}",
        f"{m:02d}/{dd:02d}/{y}",
        f"{m:02d}/{dd:02d}/{y % 100:02d}",
        f"{m}/{dd}/{y % 100:02d}",
        f"{dd:02d}/{m:02d}/{y}",
        d.isoformat(),
        d.strftime("%Y%m%d"),
        d.strftime("%b %d, %Y"),
        f"{m}/{dd}",
        d.strftime("%B %d").replace(" 0", " "),
        d.strftime("%b %d"),
        f"{d.strftime('%b')} {dd}, {y}",
    ]


def locate_date(doc: Document, value: str | None, line_ids: list[int]) -> FieldValue:
    """A per-line date is looked for in the line first, then anywhere (a 'Required by' header)."""
    if not value:
        return FieldValue(value=None)
    try:
        d = date.fromisoformat(value)
    except ValueError:
        return FieldValue(value=value, found=False)
    forms = [_norm(s) for s in date_renderings(d)]
    long_forms = [f for f in forms if len(f) >= 8]  # safe to find inside a longer cell ("required by 12/19/2026")
    for scope in (sorted(set(line_ids)), [ln.id for ln in doc.lines]):
        for lid in scope:
            words = doc.lines[lid].words
            for i in range(len(words)):
                if any(f in _norm(words[i].text) for f in long_forms):
                    return FieldValue(value=value, refs=[Ref(line=lid, word=i)])
                for j in range(i + 1, min(i + 4, len(words) + 1)):
                    if _norm("".join(w.text for w in words[i:j])) in forms:
                        return FieldValue(value=value, refs=[Ref(line=lid, word=k) for k in range(i, j)])
    return FieldValue(value=value, found=False)
