"""Turn any supported file into a `Document`: positioned words grouped into lines.

    pdf (text layer)  -> pdfplumber words, in points
    pdf (image only)  -> rendered at 300 dpi, table rules removed, Tesseract words with confidence
    xlsx / csv        -> one word per non-empty cell, in cell units
    eml               -> one line per body line, in character units; quoted lines are marked
"""

from __future__ import annotations

from pathlib import Path

from ..doc import Document
from .email import read_email
from .pdf import read_pdf
from .sheet import read_csv, read_xlsx

SUPPORTED = {".pdf", ".xlsx", ".csv", ".eml"}


class UnsupportedFile(ValueError):
    pass


def ingest(path: Path, doc_id: str | None = None, ocr_cache: Path | None = None) -> Document:
    """Read one file. `ocr_cache` is a folder of Tesseract output keyed by file hash and page, so a
    scanned document is read the same way on every machine once it has been read once."""
    doc_id = doc_id or path.stem
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return read_pdf(path, doc_id, ocr_cache)
    if suffix == ".xlsx":
        return read_xlsx(path, doc_id)
    if suffix == ".csv":
        return read_csv(path, doc_id)
    if suffix == ".eml":
        return read_email(path, doc_id)
    raise UnsupportedFile(f"{path.name}: rfq-match reads {', '.join(sorted(SUPPORTED))}, not {suffix or 'files without an extension'}")
