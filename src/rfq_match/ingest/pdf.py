"""PDFs: the text layer when there is one, OCR when the page is only an image."""

from __future__ import annotations

from pathlib import Path

import pdfplumber

from ..doc import Document, Page, TextLine, Word
from .lines import group_lines
from .ocr import ocr_page

MIN_TEXT_CHARS = 20  # fewer characters than this on a page means it is a scan


def read_pdf(path: Path, doc_id: str, ocr_cache: Path | None) -> Document:
    pages: list[Page] = []
    lines: list[TextLine] = []
    scanned = False
    with pdfplumber.open(path) as pdf:
        for n, p in enumerate(pdf.pages, start=1):
            page = Page(number=n, width=float(p.width), height=float(p.height), units="pt")
            pages.append(page)
            raw = p.extract_words(x_tolerance=1.5, y_tolerance=3, keep_blank_chars=False)
            if sum(len(w["text"]) for w in raw) >= MIN_TEXT_CHARS:
                words = [Word(text=w["text"], x0=w["x0"], y0=w["top"], x1=w["x1"], y1=w["bottom"]) for w in raw]
            else:
                scanned = True
                words, page.rotation = ocr_page(path, n - 1, ocr_cache)
            lines += group_lines(words, n, len(lines))
    return Document(id=doc_id, path=str(path), kind="scan" if scanned else "pdf", pages=pages, lines=lines)
