"""Writes one sample RFQ in the form a customer sent it: a PDF form, a scanned PDF, a spreadsheet,
a CSV export from the customer's ERP, or an email."""

from __future__ import annotations

import csv
import io
import random
import re
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

import numpy as np
from fpdf import FPDF
from fpdf.fonts import FontFace
from openpyxl import Workbook
from PIL import Image, ImageFilter

UOM_WORDS = {
    "EA": ["EA", "ea", "pcs", "each"],
    "BX": ["BX", "box", "boxes"],
    "PK": ["PK", "pk", "pkg"],
    "FT": ["FT", "ft", "feet"],
    "RL": ["RL", "roll", "rolls"],
    "PR": ["PR", "pr", "pair"],
}
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 10: "ten", 12: "a dozen"}


@dataclass
class Line:
    pn: str | None
    description: str
    qty: int
    uom: str
    need_date: str | None  # ISO date, or None
    expected: list[str]  # acceptable Harbor Line SKUs; empty = we don't stock it
    note: str  # "stocked", "not stocked", "off catalog"
    uom_written: str = ""


@dataclass
class Customer:
    name: str
    city: str
    domain: str
    buyer: str
    phone: str
    day_first: bool = False
    categories: list[str] = field(default_factory=list)


@dataclass
class Rfq:
    id: str
    kind: str  # pdf, scan, xlsx, csv, email
    customer: Customer
    rfq_no: str
    sent: date
    need_text: str  # the required-by date as written on the document
    lines: list[Line]
    template: str = "A"
    date_style: int = 0


def fmt_date(d: date, customer: Customer, style: int) -> str:
    """One customer's forms always write dates the same way; a Canadian customer writes the day first."""
    if customer.day_first:
        return f"{d.day:02d}/{d.month:02d}/{d.year}"
    return [
        f"{d.month}/{d.day}/{d.year}",
        d.strftime("%b %d, %Y"),
        f"{d.month:02d}/{d.day:02d}/{d.year % 100:02d}",
    ][style % 3]


# --- PDF ------------------------------------------------------------------------------------


def _pdf(r: Rfq, rng: random.Random) -> FPDF:
    pdf = FPDF(format="letter", unit="pt")
    pdf.creation_date = datetime(r.sent.year, r.sent.month, r.sent.day, 9, 0, tzinfo=UTC)
    pdf.set_auto_page_break(True, margin=54)
    pdf.set_margins(48, 44, 48)
    pdf.add_page()
    c = r.customer
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 18, c.name.upper() if r.template == "B" else c.name, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 12, f"{c.city}   |   Purchasing: {c.buyer}   |   {c.phone}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(10)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(
        0,
        16,
        "REQUEST FOR QUOTATION" if r.template != "C" else "Quote Request",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_font("Helvetica", "", 9.5)
    to = "Harbor Line Supply, Inside Sales"
    pdf.cell(260, 13, f"RFQ No: {r.rfq_no}")
    pdf.cell(0, 13, f"To: {to}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(260, 13, f"Date: {fmt_date(r.sent, c, r.date_style)}")
    if r.need_text:
        pdf.cell(0, 13, f"Required by: {r.need_text}", new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.ln(13)
    pdf.ln(12)
    pdf.set_font("Helvetica", "", 9)
    head = FontFace(emphasis="BOLD", fill_color=(232, 232, 232))
    cols: tuple[str, ...]
    widths: tuple[int, ...]
    rows: list[tuple[str, ...]]
    if r.template == "A":
        cols = ("Line", "Qty", "UOM", "Part Number", "Description", "Need By")
        widths = (30, 36, 36, 104, 230, 80)
        rows = [
            (
                str(i + 1),
                str(ln.qty),
                ln.uom_written,
                ln.pn or "",
                ln.description,
                fmt_date(date.fromisoformat(ln.need_date), c, r.date_style) if ln.need_date else "",
            )
            for i, ln in enumerate(r.lines)
        ]
    elif r.template == "B":
        cols = ("Item", "Description", "Mfr Part #", "Quantity", "U/M")
        widths = (34, 260, 120, 60, 42)
        rows = [
            (f"{(i + 1) * 10}", ln.description, ln.pn or "", str(ln.qty), ln.uom_written)
            for i, ln in enumerate(r.lines)
        ]
    else:
        cols = ("Qty", "Unit", "Description / part no.")
        widths = (44, 44, 428)
        rows = [
            (str(ln.qty), ln.uom_written, f"{ln.pn}  {ln.description}" if ln.pn else ln.description) for ln in r.lines
        ]
    layout = {"A": "ALL", "B": "HORIZONTAL_LINES", "C": "SINGLE_TOP_LINE"}[r.template]
    with pdf.table(
        col_widths=widths,
        width=sum(widths),
        align="LEFT",
        line_height=12,
        headings_style=head,
        borders_layout=layout,
        padding=3,
        text_align="LEFT",
    ) as table:
        hrow = table.row()
        for h in cols:
            hrow.cell(h)
        for row in rows:
            tr = table.row()
            for v in row:
                tr.cell(v)
    pdf.ln(14)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.multi_cell(
        0,
        11,
        "Please quote price each, lead time and freight terms. Substitutes must be noted on the quote.\n"
        f"Send quotes to {c.buyer.split()[0].lower()}@{c.domain}.",
    )
    return pdf


def write_pdf(r: Rfq, path: Path, rng: random.Random) -> None:
    _pdf(r, rng).output(str(path))


def _noise(size: tuple[int, int], sigma: float, rng: random.Random) -> Image.Image:
    """Gaussian grain around mid-gray, seeded so the sample set rebuilds byte for byte."""
    gen = np.random.default_rng(rng.getrandbits(32))
    grain = gen.normal(128, sigma, (size[1], size[0])).clip(0, 255).astype(np.uint8)
    return Image.fromarray(grain)


def write_scan(r: Rfq, path: Path, rng: random.Random, quality: str) -> None:
    """Prints the form, then 'scans' it: rasterized, tilted, blurred, speckled and compressed."""
    import pypdfium2 as pdfium

    buf = io.BytesIO(bytes(_pdf(r, rng).output()))
    doc = pdfium.PdfDocument(buf)
    dpi = 200 if quality == "office" else 120
    pages = []
    for page in doc:
        img = page.render(scale=dpi / 72).to_pil().convert("L")
        img = img.rotate(rng.uniform(-1.4, 1.4), resample=Image.Resampling.BICUBIC, fillcolor=250)
        if quality == "office":
            img = img.filter(ImageFilter.GaussianBlur(0.7))
            img = Image.blend(img, _noise(img.size, 18, rng), 0.08)
            img = img.point(lambda v: min(255, int(v * 0.96 + 12)))
        else:  # fax: low resolution, hard threshold, speckle
            img = img.filter(ImageFilter.GaussianBlur(0.5))
            img = Image.blend(img, _noise(img.size, 40, rng), 0.12)
            img = img.point(lambda v: 255 if v > 150 else 0).convert("L")
        out = io.BytesIO()
        img.save(out, "JPEG", quality=55 if quality == "office" else 70)
        pages.append(Image.open(io.BytesIO(out.getvalue())))
    stamp = datetime(r.sent.year, r.sent.month, r.sent.day, 9, 30, tzinfo=UTC).timetuple()
    pages[0].save(
        path, "PDF", resolution=dpi, save_all=True, append_images=pages[1:], creationDate=stamp, modDate=stamp
    )


# --- spreadsheets ---------------------------------------------------------------------------

SHEET_HEADERS = [
    ("Line #", "Qty", "UOM", "Part #", "Description", "Date Needed"),
    ("Item", "Description", "Mfr P/N", "QTY", "Unit", "Req Date"),
    ("Description", "Part Number", "Quantity Req'd", "U/M", "Notes"),
]


def write_xlsx(r: Rfq, path: Path, rng: random.Random) -> None:
    wb = Workbook()
    wb.properties.created = datetime(r.sent.year, r.sent.month, r.sent.day, 9, 0)
    wb.properties.modified = wb.properties.created
    wb.properties.creator = r.customer.buyer
    ws = wb.active
    assert ws is not None
    ws.title = "RFQ"
    c = r.customer
    ws["A1"] = c.name
    ws["A2"] = f"RFQ {r.rfq_no}"
    ws["A3"] = f"Buyer: {c.buyer} ({c.phone})"
    if r.need_text:
        ws["A4"] = f"All items required by {r.need_text}"
    hdr = SHEET_HEADERS[int(r.template) % 3]
    start = 6
    for j, h in enumerate(hdr):
        ws.cell(start, j + 1, h)
    for i, ln in enumerate(r.lines):
        need = date.fromisoformat(ln.need_date) if ln.need_date else None
        vals: dict[str, object] = {
            "Line #": i + 1,
            "Item": i + 1,
            "Qty": ln.qty,
            "QTY": ln.qty,
            "Quantity Req'd": ln.qty,
            "UOM": ln.uom_written,
            "Unit": ln.uom_written,
            "U/M": ln.uom_written,
            "Part #": ln.pn or "",
            "Mfr P/N": ln.pn or "",
            "Part Number": ln.pn or "",
            "Description": ln.description,
            "Date Needed": need,
            "Req Date": need,
            "Notes": "",
        }
        for j, h in enumerate(hdr):
            cell = ws.cell(start + 1 + i, j + 1, vals[h])
            if isinstance(vals[h], date):
                cell.number_format = "mm/dd/yyyy"
    widths = {"Description": 48, "Part #": 18, "Mfr P/N": 18, "Part Number": 18}
    for j, h in enumerate(hdr):
        ws.column_dimensions[chr(65 + j)].width = widths.get(h, 11)
    wb.save(path)
    _fix_zip_times(path)


def _pin_modified(core: bytes) -> bytes:
    created = re.search(rb"<dcterms:created[^>]*>([^<]+)<", core)
    if not created:
        return core
    return re.sub(rb"(<dcterms:modified[^>]*>)[^<]+(<)", rb"\g<1>" + created.group(1) + rb"\g<2>", core)


def _fix_zip_times(path: Path) -> None:
    """openpyxl stamps the zip entries and docProps' modified date with the current time; pin both so the
    file rebuilds byte for byte."""
    with zipfile.ZipFile(path) as z:
        entries = [(i, z.read(i.filename)) for i in z.infolist()]
    entries = [(i, _pin_modified(d) if i.filename == "docProps/core.xml" else d) for i, d in entries]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in entries:
            fixed = zipfile.ZipInfo(info.filename, date_time=(2026, 11, 1, 0, 0, 0))
            fixed.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(fixed, data)


def write_csv(r: Rfq, path: Path, rng: random.Random) -> None:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["REQ_NO", "LINE", "ITEM_NO", "ITEM_DESC", "QTY_REQ", "UOM", "DATE_REQ", "BUYER"])
    for i, ln in enumerate(r.lines):
        need = ln.need_date.replace("-", "") if ln.need_date else ""
        w.writerow(
            [
                r.rfq_no,
                i + 1,
                ln.pn or "",
                ln.description.upper(),
                ln.qty,
                ln.uom,
                need,
                r.customer.buyer.upper(),
            ]
        )
    path.write_text(out.getvalue(), encoding="utf-8")


# --- email ----------------------------------------------------------------------------------


def email_line(ln: Line, rng: random.Random, n: int) -> str:
    """Customers write lists, sentences and everything between; a pack or a length always names its unit."""
    u = ln.uom_written
    body = f"{ln.pn} {ln.description}" if ln.pn else ln.description
    if ln.pn and rng.random() < 0.3:
        body = f"{ln.description} (P/N {ln.pn})"
    word = NUMBER_WORDS.get(ln.qty)
    forms = [
        f"- {ln.qty} {u} {body}",
        f"qty {ln.qty} {u} - {body}",
        f"{n}. {body} - {ln.qty} {u}",
        f"Need {ln.qty} {u} of the {body}",
        f"Could you also price {ln.qty} {u} {body}?",
        f"* {body}, {ln.qty} {u}",
    ]
    if word and ln.uom in ("BX", "PK", "RL"):
        forms.append(f"Also need {word} {u} of {body}.")
    if ln.uom == "EA":
        forms += [f"({ln.qty}) {body}", f"{ln.qty} x {body}", f"{body} x{ln.qty}", f"{body} -- qty {ln.qty}"]
        if word:
            forms.append(f"We are also out of {body}, could use {word}.")
    return rng.choice(forms)


CHATTER = [
    "Same brand as last order is fine.",
    "Let me know if anything is on backorder.",
    "Partial shipments are OK.",
    "Please include freight to our dock.",
]


def write_email(r: Rfq, path: Path, rng: random.Random, old: list[Line] | None = None) -> None:
    c = r.customer
    msg = EmailMessage()
    msg["From"] = f"{c.buyer} <{c.buyer.split()[0].lower()}@{c.domain}>"
    msg["To"] = "Harbor Line Supply <sales@harborline.example>"
    msg["Subject"] = rng.choice([f"RFQ {r.rfq_no}", f"Quote request - {r.rfq_no}", f"Re: pricing {r.rfq_no}"])
    msg["Date"] = format_datetime(datetime(r.sent.year, r.sent.month, r.sent.day, 8, rng.randrange(60), tzinfo=UTC))
    msg["Message-ID"] = f"<{r.id}@{c.domain}>"
    first = c.buyer.split()[0]
    greet = rng.choice(["Hi team,", "Good morning,", "Hello Harbor Line,", "Hi,"])
    ask = rng.choice(
        [
            "Please quote the following:",
            "Can you price these out for me?",
            "Need a quote on:",
            "Looking for pricing and availability on the below.",
        ]
    )
    lines = [email_line(ln, rng, i + 1) for i, ln in enumerate(r.lines)]
    if len(lines) > 2 and rng.random() < 0.4:
        lines.insert(rng.randrange(1, len(lines)), rng.choice(CHATTER))
    need = f"\nWe need these by {r.need_text}." if r.need_text else "\nASAP if you have them on the shelf."
    sig = f"\nThanks,\n{c.buyer}\nMaintenance Purchasing, {c.name}\n{c.phone} ext {rng.randrange(100, 400)}\n{c.city}"
    body = f"{greet}\n\n{ask}\n\n" + "\n".join(lines) + "\n" + need + "\n" + sig + "\n"
    if old:
        sent = r.sent.replace(day=max(1, r.sent.day - 9))
        body += (
            f"\n\nOn {sent.strftime('%a, %b %d, %Y')} at 7:12 AM, {c.buyer} <{first.lower()}@{c.domain}> wrote:\n"
            + "\n".join(f"> {email_line(ln, rng, i + 1)}" for i, ln in enumerate(old))
            + "\n> \n> Thanks,\n> "
            + first
            + "\n"
        )
    msg.set_content(body, cte="8bit")
    path.write_bytes(bytes(msg))
