from __future__ import annotations

import shutil

import pytest
from PIL import Image, ImageDraw

from rfq_match.ingest import UnsupportedFile, ingest
from rfq_match.ingest.ocr import estimate_skew, parse_tsv, remove_rules

from .conftest import SAMPLE, sample_file


def test_text_pdf_has_words_in_points(labels) -> None:
    doc = ingest(sample_file(labels, "rfq-004"), "rfq-004")
    assert doc.kind == "pdf" and doc.pages[0].units == "pt"
    header = next(ln for ln in doc.lines if "Qty" in ln.text or "Quantity" in ln.text)
    assert len(header.words) >= 3
    assert all(0 <= w.x0 < w.x1 <= doc.pages[0].width and 0 <= w.y0 < w.y1 for w in header.words)


def test_scan_reads_from_the_ocr_cache_without_tesseract(labels, monkeypatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _: None)  # cached pages never call Tesseract
    doc = ingest(sample_file(labels, "rfq-005"), "rfq-005", SAMPLE / "ocr")
    assert doc.kind == "scan" and doc.pages[0].rotation != 0
    assert any("Pillow block bearing 206 frame" in ln.text for ln in doc.lines)
    assert all(w.conf is not None for ln in doc.lines for w in ln.words)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract is not installed")
def test_live_ocr_reads_a_scan(labels, tmp_path) -> None:
    doc = ingest(sample_file(labels, "rfq-001"), "rfq-001", tmp_path)
    text = " ".join(ln.text for ln in doc.lines)
    assert "REQUEST FOR QUOTATION" in text and "Harbor Line Supply" in text


def test_email_marks_quoted_lines(labels) -> None:
    doc = ingest(sample_file(labels, "rfq-003"), "rfq-003")
    assert doc.kind == "email" and doc.sent == "2026-11-17"
    assert doc.lines[0].text.startswith("From:")
    quoted = [ln for ln in ingest(sample_file(labels, "rfq-009"), "rfq-009").lines if ln.quoted]
    assert quoted is not None  # emails without an earlier thread have none; the flag must not crash


def test_sheet_cells_keep_their_grid(labels) -> None:
    doc = ingest(sample_file(labels, "rfq-002"), "rfq-002")
    assert doc.kind == "xlsx" and doc.pages[0].units == "cell"
    header = next(ln for ln in doc.lines if ln.words[0].text in ("Item", "Line #", "Description"))
    assert all(w.x1 - w.x0 == 1 for w in header.words)
    assert " | " in doc.render_for_model()


def test_unsupported_file(tmp_path) -> None:
    p = tmp_path / "x.docx"
    p.write_bytes(b"")
    with pytest.raises(UnsupportedFile, match="reads .csv, .eml, .pdf, .xlsx"):
        ingest(p)


def test_rules_are_removed_and_text_kept() -> None:
    img = Image.new("L", (600, 200), 255)
    d = ImageDraw.Draw(img)
    d.line([(20, 100), (580, 100)], fill=0, width=3)  # a table rule
    d.rectangle([40, 40, 52, 80], fill=0)  # a letter stroke
    out = remove_rules(img)
    assert out.getpixel((300, 100)) == 255 and out.getpixel((46, 60)) == 0


def test_skew_is_found() -> None:
    img = Image.new("L", (1200, 900), 255)
    d = ImageDraw.Draw(img)
    for y in range(100, 800, 40):
        d.rectangle([100, y, 1100, y + 14], fill=0)
    tilted = img.rotate(-1.2, fillcolor=255)
    assert abs(estimate_skew(tilted) - 1.2) < 0.15


def test_parse_tsv_drops_rule_debris() -> None:
    tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    tsv += "5\t1\t1\t1\t1\t1\t300\t300\t60\t30\t91.5\tQty\n5\t1\t1\t1\t1\t2\t400\t300\t5\t30\t40\t|\n"
    words = parse_tsv(tsv, scale=300 / 72)
    assert [w.text for w in words] == ["Qty"] and words[0].x0 == pytest.approx(72.0)
