"""The rules extractor: no model, no key. A baseline, and the stand-in the tests run on.

Tables (PDF forms, scans, spreadsheets, CSV exports): find the header row, turn its cells into column
spans, read each row that has a quantity, and fold wrapped description lines into the nearest row.
Emails: a handful of "quantity first" and "quantity last" line patterns. It cannot read sentences
("also need two boxes of..."), so the accuracy report shows exactly what that costs.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from dateutil import parser as dateparser
from rapidfuzz import fuzz

from ..doc import Document, TextLine, Word
from .locate import locate_date, locate_qty, locate_text, locate_uom
from .model import UOM_OF, ExtractedLine, Extraction, normalize_uom

HEADERS = {
    "line": ["line", "line #", "line no", "item", "ln", "line_no", "line nbr"],
    "qty": ["qty", "quantity", "qty req", "qty_req", "quantity req'd", "qty req'd", "qty ordered"],
    "uom": ["uom", "unit", "u/m", "um", "units"],
    "part_number": [
        "part number",
        "part #",
        "part no",
        "mfr part #",
        "mfr p/n",
        "p/n",
        "item_no",
        "item no",
        "part",
    ],
    "description": ["description", "desc", "item_desc", "description / part no."],
    "need_date": [
        "need by",
        "date needed",
        "req date",
        "date_req",
        "required",
        "due date",
        "need date",
        "date req",
    ],
}
DOC_DATE = re.compile(
    r"(?:required by|need(?:ed)? (?:these |it |them )?by|items required by|due by)[:\s]+(.+?)\.?$", re.I
)
RFQ_NO = re.compile(r"\bRFQ(?: No)?[:#]?\s*([A-Z]{2,5}-\d{3,})", re.I)
SIZE = re.compile(r"^(\d+-)?\d+/\d+\"?(-\d+)?$|^\d*\.\d+\"?$|^#\d+$|^M\d+(x[\d.]+)?$|^-\d+$|^\d+(mm|in|ft)$", re.I)


def looks_like_pn(token: str) -> bool:
    t = token.strip(",;:()[]")
    if len(t) < 3 or SIZE.match(t) or t.lower() in UOM_OF:
        return False
    if "/" in t and not re.search(r"/[A-Z]", t, re.I):
        return False
    digits = any(c.isdigit() for c in t)
    alpha = any(c.isalpha() for c in t)
    if digits and alpha:
        return True
    return digits and "-" in t and (len(t) >= 7 or t.count("-") >= 2)


def split_pn(text: str) -> tuple[str | None, str]:
    """'(P/N X)' anywhere, else a part-number-looking first token."""
    m = re.search(r"\(P/N\s+([^)]+)\)", text, re.I)
    if m:
        return m.group(1).strip(), (text[: m.start()] + text[m.end() :]).strip()
    first, _, rest = text.strip().partition(" ")
    if rest and looks_like_pn(first):
        return first.strip(",;:"), rest.strip()
    return None, text.strip()


def parse_date(text: str, sent: date | None) -> date | None:
    t = text.strip().rstrip(".")
    if not t or t.upper() == "ASAP":
        return None
    if re.fullmatch(r"\d{8}", t):
        t = f"{t[:4]}-{t[4:6]}-{t[6:]}"
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", t)
    day_first = bool(m and int(m.group(1)) > 12)
    default = date(sent.year if sent else 2026, 1, 1)
    try:
        dt = dateparser.parse(t, dayfirst=day_first, default=dateparser.parse(default.isoformat()), fuzzy=True)
    except (ValueError, OverflowError):
        return None
    d = dt.date()
    if sent and not re.search(r"\d{4}", t) and d < sent:
        d = d.replace(year=d.year + 1)
    return d


def _header_field(text: str, min_score: float = 80) -> str | None:
    t = text.lower().strip(" :‘'\"“”")
    best, score = None, 0.0
    for field, names in HEADERS.items():
        for n in names:
            s = 100.0 if t == n else fuzz.ratio(t, n)
            if s > score:
                best, score = field, s
    return best if score >= min_score else None


@dataclass
class Column:
    field: str
    start: float
    label: str


def _header_cells(ln: TextLine) -> list[tuple[str, float]]:
    """Header words grouped into cells by the longest known header phrase at each position (so "Line Qty"
    is two columns however tight the spacing, and an OCR'd "Description part no." is still one)."""
    words = ln.words
    cells: list[tuple[str, float]] = []
    i = 0
    while i < len(words):
        for span in (3, 2, 1):
            chunk = words[i : i + span]
            if len(chunk) < span or any(b.x0 - a.x1 > 18 for a, b in zip(chunk, chunk[1:], strict=False)):
                continue
            text = " ".join(w.text for w in chunk)
            if span == 1 or _header_field(text, min_score=90):
                cells.append((text, chunk[0].x0))
                i += span
                break
    return cells


def find_header(doc: Document) -> tuple[int, list[Column]] | None:
    grid = doc.kind in ("xlsx", "csv")
    for ln in doc.lines:
        cells = [(w.text, w.x0) for w in ln.words] if grid else _header_cells(ln)
        cols = []
        for text, x in cells:
            f = _header_field(text)
            if f:
                cols.append(Column(f, x, text.lower()))
        fields = {c.field for c in cols}
        if len(cols) >= 3 and "qty" in fields and ("description" in fields or "part_number" in fields):
            return ln.id, cols
    return None


def column_of(w: Word, cols: list[Column], grid: bool) -> Column | None:
    """The column a word sits in: the same cell index on a sheet, else the last column starting left of it."""
    if grid:
        return next((c for c in cols if int(c.start) == int(w.x0)), None)
    col = None
    for c in sorted(cols, key=lambda c: c.start):
        if w.x0 >= c.start - 6:
            col = c
    return col


def qty_column(doc: Document) -> Callable[[Word], bool] | None:
    """For grounding: a test for "this word is in the quantity column", when the document has a table header."""
    found = find_header(doc)
    if not found:
        return None
    _, cols = found
    grid = doc.kind in ("xlsx", "csv")

    def test(w: Word) -> bool:
        c = column_of(w, cols, grid)
        return c is not None and c.field == "qty"

    return test


def _assign(ln: TextLine, cols: list[Column], grid: bool) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for i, w in enumerate(ln.words):
        col = column_of(w, cols, grid)
        if col:
            out.setdefault(col.field, []).append(i)
    return out


def extract_table(doc: Document, sent: date | None, doc_date: date | None) -> list[ExtractedLine]:
    found = find_header(doc)
    if not found:
        return []
    header_id, cols = found
    grid = doc.kind in ("xlsx", "csv")
    header_text = doc.lines[header_id].text.lower()
    rows: list[tuple[TextLine, dict[str, list[int]]]] = []
    extra: list[tuple[TextLine, dict[str, list[int]]]] = []
    for ln in doc.lines[header_id + 1 :]:
        if ln.text.lower() == header_text:
            continue  # the header repeated on a new page
        cells = _assign(ln, cols, grid)
        qty_words = [ln.words[i].text for i in cells.get("qty", [])]
        has_qty = any(re.fullmatch(r"[(\[]?\d[\d,]*(\.0+)?[)\]]?", t) for t in qty_words)
        if has_qty:
            rows.append((ln, cells))
        elif grid:
            continue
        elif len(cells) >= 3 or (
            rows and ln.page == rows[-1][0].page and ln.words[0].y0 - rows[-1][0].words[0].y1 > 30
        ):
            break  # the footer, or the end of the table
        else:
            extra.append((ln, cells))
    groups: list[list[tuple[TextLine, dict[str, list[int]]]]] = [[r] for r in rows]
    for ln, cells in extra:  # a wrapped description belongs to the row nearest it on the page
        if not groups:
            break
        cy = (ln.box[1] + ln.box[3]) / 2
        best = min(groups, key=lambda g: (g[0][0].page != ln.page, abs((g[0][0].box[1] + g[0][0].box[3]) / 2 - cy)))
        best.append((ln, cells))
    pn_first = any(c.field == "description" and "part" in c.label for c in cols)
    in_qty = qty_column(doc)
    out = []
    for n, g in enumerate(groups, start=1):
        g.sort(key=lambda t: (t[0].page, t[0].box[1]))

        def text_of(field: str, _g: list[tuple[TextLine, dict[str, list[int]]]] = g) -> str:
            return " ".join(ln.words[i].text for ln, cells in _g for i in cells.get(field, []))

        ids = [ln.id for ln, _ in g]
        desc, pn = text_of("description"), text_of("part_number") or None
        if pn_first and not pn:
            pn, desc = split_pn(desc)
        qty_text = text_of("qty").strip("()[]").replace(",", "")
        qty = int(float(qty_text.split()[0])) if qty_text and re.match(r"\d", qty_text) else None
        uom_word = text_of("uom")
        uom = normalize_uom(uom_word.split()[0]) if uom_word else None
        need = parse_date(text_of("need_date"), sent) if text_of("need_date") else doc_date
        out.append(
            ExtractedLine(
                n=n,
                source_lines=ids,
                part_number=locate_text(doc, pn, ids, exact=True),
                description=locate_text(doc, desc, ids),
                qty=locate_qty(doc, qty, ids, in_qty),
                uom=locate_uom(doc, uom or ("EA" if qty else None), ids),
                need_date=locate_date(doc, need.isoformat() if need else None, ids),
            )
        )
    return out


UNIT = r"(?P<unit>" + "|".join(sorted((re.escape(w) for w in UOM_OF), key=len, reverse=True)) + r")\.?"
QTY = r"(?P<qty>\d[\d,]*)"
EMAIL_PATTERNS = [  # list lines with the quantity first or last; sentences are out of reach
    re.compile(r"^[-*•]?\s*(?:qty\s+)?\(?" + QTY + r"\)?\s+" + UNIT + r"\s+(?:[-:]\s+)?(?P<body>.+)$", re.I),
    re.compile(r"^[-*•]?\s*(?:qty\s+)?\(" + QTY + r"\)\s+(?P<body>.+)$", re.I),
    re.compile(r"^[-*•]?\s*" + QTY + r"\s*x\s+(?P<body>.+)$", re.I),
    re.compile(r"^(?:[-*•]|\d+[.)])\s*(?P<body>.+?)(?:,|\s+-)\s*" + QTY + r"\s+" + UNIT + r"$", re.I),
    re.compile(r"^[-*•]?\s*(?P<body>.+?)\s+(?:x\s?|--\s*qty\s+)" + QTY + r"$", re.I),
]
SIGN_OFF = re.compile(r"^(thanks|thank you|regards|best|cheers|sincerely|--)\b", re.I)


def extract_email(doc: Document, sent: date | None, doc_date: date | None) -> list[ExtractedLine]:
    out: list[ExtractedLine] = []
    for ln in doc.lines:
        if ln.quoted or ln.id < 3:
            continue
        text = ln.text.strip()
        if SIGN_OFF.match(text):
            break  # the signature: phone numbers and extensions are not quantities
        for pat in EMAIL_PATTERNS:
            m = pat.match(text)
            if not m:
                continue
            gd = m.groupdict()
            pn, desc = split_pn(gd["body"].rstrip("."))
            qty = int(gd["qty"].replace(",", ""))
            uom = normalize_uom(gd.get("unit")) or "EA"
            ids = [ln.id]
            out.append(
                ExtractedLine(
                    n=len(out) + 1,
                    source_lines=ids,
                    part_number=locate_text(doc, pn, ids, exact=True),
                    description=locate_text(doc, desc, ids),
                    qty=locate_qty(doc, qty, ids),
                    uom=locate_uom(doc, uom, ids),
                    need_date=locate_date(doc, doc_date.isoformat() if doc_date else None, ids),
                )
            )
            break
    return out


def document_facts(doc: Document) -> tuple[date | None, date | None, str | None]:
    """(sent, required-by for the whole RFQ, RFQ number) from the header lines."""
    sent = date.fromisoformat(doc.sent) if doc.sent else None
    need, rfq = None, None
    for ln in doc.lines:
        t = ln.text
        if sent is None and (m := re.search(r"\bDate:\s*(.+?)(?:\s{2,}|$|Required)", t)):
            sent = parse_date(m.group(1), None)
        if need is None and (m := DOC_DATE.search(t)):
            need = parse_date(m.group(1), sent)
        if rfq is None and (m := RFQ_NO.search(t)):
            rfq = m.group(1)
    return sent, need, rfq


def extract(doc: Document) -> Extraction:
    sent, need, rfq = document_facts(doc)
    lines = extract_email(doc, sent, need) if doc.kind == "email" else extract_table(doc, sent, need)
    return Extraction(doc_id=doc.id, extractor="rules", lines=lines, rfq_no=rfq)
