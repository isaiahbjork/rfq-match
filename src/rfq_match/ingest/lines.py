"""Group positioned words into text lines (shared by the PDF and OCR readers)."""

from __future__ import annotations

from ..doc import TextLine, Word


def group_lines(words: list[Word], page: int, start_id: int) -> list[TextLine]:
    """Words whose vertical centers sit within half a word height of a line's center join that line."""
    lines: list[list[Word]] = []
    centers: list[float] = []
    for w in sorted(words, key=lambda w: ((w.y0 + w.y1) / 2, w.x0)):
        c = (w.y0 + w.y1) / 2
        h = max(w.y1 - w.y0, 1.0)
        if lines and abs(c - centers[-1]) <= h * 0.5:
            lines[-1].append(w)
            n = len(lines[-1])
            centers[-1] = centers[-1] + (c - centers[-1]) / n
        else:
            lines.append([w])
            centers.append(c)
    return [TextLine(id=start_id + i, page=page, words=sorted(ws, key=lambda w: w.x0)) for i, ws in enumerate(lines)]
