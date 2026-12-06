"""Turn any supported file into a `Document`: positioned words grouped into lines.

pdf (text layer)  -> pdfplumber words, in points
pdf (image only)  -> rendered at 300 dpi, table rules removed, Tesseract words with confidence
xlsx / csv        -> one word per non-empty cell, in cell units
eml               -> one line per body line, in character units; quoted lines are marked. Each PDF, xlsx
                     or csv attachment becomes its own document (`ingest_all`), with the email's text as context.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..doc import Document
from .email import attachments, read_email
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
    raise UnsupportedFile(
        f"{path.name}: rfq-match reads {', '.join(sorted(SUPPORTED))}, not {suffix or 'files without an extension'}"
    )


def ingest_all(
    path: Path, doc_id: str | None = None, ocr_cache: Path | None = None, attach_dir: Path | None = None
) -> list[Document]:
    """`ingest`, plus one document per readable email attachment, saved under `attach_dir` (so the review
    screen can show its pages) and given the email's unquoted text as context for the extractor."""
    doc = ingest(path, doc_id, ocr_cache)
    if doc.kind != "email" or attach_dir is None:
        return [doc]
    out = [doc]
    context = "\n".join(ln.text for ln in doc.lines if not ln.quoted)
    for name, data in attachments(path):
        target = attach_dir / doc.id / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        child = ingest(target, f"{doc.id}~{re.sub(r'[^A-Za-z0-9._-]+', '-', Path(name).stem)}", ocr_cache)
        out.append(child.model_copy(update={"parent": doc.id, "context": context, "sent": child.sent or doc.sent}))
    return out
