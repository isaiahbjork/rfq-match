"""Emails: the plain-text body (or the HTML body as text), one line per body line, and the attachments
rfq-match can read (PDF, xlsx, csv), which become documents of their own (see `ingest.ingest_all`)."""

from __future__ import annotations

import html
import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path

from ..doc import Document, Page, TextLine, Word

TOKEN = re.compile(r"\S+")
QUOTE_INTRO = re.compile(r"^(On .+ wrote:|-+ ?Original Message ?-+|From: .+)$")


def _body(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    text = part.get_content()
    if part.get_content_type() == "text/html":
        text = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", text, flags=re.I)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return text.replace("\r\n", "\n")


def read_email(path: Path, doc_id: str) -> Document:
    msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    assert isinstance(msg, EmailMessage)
    sent = None
    if msg["Date"]:
        try:
            sent = parsedate_to_datetime(str(msg["Date"])).date().isoformat()
        except (TypeError, ValueError):
            sent = None
    header = [
        f"From: {msg['From'] or ''}",
        f"Subject: {msg['Subject'] or ''}",
        f"Date: {msg['Date'] or ''}",
        "",
    ]
    raw = header + _body(msg).split("\n")
    lines: list[TextLine] = []
    in_quote = False
    width = 1
    for y, text in enumerate(raw):
        stripped = text.strip()
        if y >= len(header) and QUOTE_INTRO.match(stripped):
            in_quote = True
        words = [Word(text=m.group(), x0=m.start(), y0=y, x1=m.end(), y1=y + 1) for m in TOKEN.finditer(text)]
        if words:
            lines.append(TextLine(id=len(lines), page=1, words=words, quoted=in_quote or stripped.startswith(">")))
            width = max(width, len(text))
    page = Page(number=1, width=width, height=len(raw), units="char")
    return Document(
        id=doc_id,
        path=str(path),
        kind="email",
        pages=[page],
        lines=lines,
        sent=sent,
        subject=str(msg["Subject"] or ""),
    )


ATTACHMENT_TYPES = (".pdf", ".xlsx", ".csv")


def attachments(path: Path) -> list[tuple[str, bytes]]:
    """(file name, bytes) of every attachment with a readable type, in the order they appear."""
    msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    assert isinstance(msg, EmailMessage)
    out = []
    for i, part in enumerate(msg.iter_attachments(), start=1):
        name = Path(part.get_filename() or f"attachment-{i}").name
        data = part.get_payload(decode=True)
        if Path(name).suffix.lower() in ATTACHMENT_TYPES and isinstance(data, bytes):
            out.append((name, data))
    return out
