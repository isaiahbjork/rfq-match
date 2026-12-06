"""The one shape every input becomes: pages of positioned words, grouped into text lines.

A PDF page is measured in points, a spreadsheet in cells (x = column, y = row) and an email in
characters (x = column, y = line number). Whatever is extracted keeps the line ids it came from, so
any field can be drawn as a box on its source.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Units = Literal["pt", "cell", "char"]
Kind = Literal["pdf", "scan", "xlsx", "csv", "email"]


class Word(BaseModel):
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float | None = None  # OCR confidence 0-100; None for text that was born digital


class TextLine(BaseModel):
    id: int
    page: int
    words: list[Word]
    quoted: bool = False  # an email line quoting an earlier message

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def box(self) -> tuple[float, float, float, float]:
        return (
            min(w.x0 for w in self.words),
            min(w.y0 for w in self.words),
            max(w.x1 for w in self.words),
            max(w.y1 for w in self.words),
        )


class Page(BaseModel):
    number: int
    width: float
    height: float
    units: Units
    rotation: float = 0.0  # degrees a scan was turned to straighten it before OCR


class Document(BaseModel):
    id: str
    path: str
    kind: Kind
    pages: list[Page]
    lines: list[TextLine]
    sent: str | None = None  # ISO date the RFQ was sent, when the document says
    subject: str | None = None
    parent: str | None = None  # for an email attachment: the email's document id
    context: str | None = None  # for an email attachment: the email's own text, given to the extractor as context

    def line(self, line_id: int) -> TextLine:
        return self.lines[line_id]

    def render_for_model(self) -> str:
        """Numbered lines. Wide gaps between words on a PDF line become ' | ', so table columns survive."""
        out: list[str] = []
        page = 0
        for ln in self.lines:
            if ln.page != page and len(self.pages) > 1:
                page = ln.page
                out.append(f"--- page {page} ---")
            if self.kind in ("xlsx", "csv"):
                cells = {int(w.x0): w.text for w in ln.words}
                text = " | ".join(cells.get(c, "") for c in range(max(cells) + 1)).rstrip(" |")
            elif self.kind in ("pdf", "scan"):
                parts = [ln.words[0].text]
                for prev, w in zip(ln.words, ln.words[1:], strict=False):
                    parts.append((" | " if w.x0 - prev.x1 > 9 else " ") + w.text)
                text = "".join(parts)
            else:
                text = ln.text
            out.append(f"L{ln.id}: {text}")
        return "\n".join(out)
