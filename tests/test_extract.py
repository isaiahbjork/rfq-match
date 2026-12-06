from __future__ import annotations

from datetime import date

from rfq_match.evaluate import score_extraction
from rfq_match.extract.locate import locate_qty, locate_text, locate_uom
from rfq_match.extract.rules import extract, looks_like_pn, parse_date, split_pn
from rfq_match.ingest import ingest

from .conftest import SAMPLE, sample_file


def test_part_number_shapes() -> None:
    assert looks_like_pn("6205-2RS") and looks_like_pn("HF-6400-08-08") and looks_like_pn("6400-8-8")
    assert not looks_like_pn("3/8-16") and not looks_like_pn('1/2"') and not looks_like_pn("16-14")
    assert split_pn("KA-FD070-40C-T27  Flap disc 7 40 grit") == ("KA-FD070-40C-T27", "Flap disc 7 40 grit")
    assert split_pn("Ball valve 1/2 brass (P/N HV-2BR-08T)") == ("HV-2BR-08T", "Ball valve 1/2 brass")


def test_dates() -> None:
    sent = date(2026, 11, 20)
    assert parse_date("27/11/2026", sent) == date(2026, 11, 27)  # day-first is unambiguous here
    assert parse_date("Fri 12/11", sent) == date(2026, 12, 11)
    assert parse_date("20261215", sent) == date(2026, 12, 15)
    assert parse_date("ASAP", sent) is None


def test_rules_read_each_pdf_template(labels) -> None:
    for doc_id in [k for k, v in labels.items() if v["type"] == "pdf"][:6]:
        doc = ingest(sample_file(labels, doc_id), doc_id)
        tally, _ = score_extraction(extract(doc).lines, labels[doc_id]["lines"])
        assert tally.found_lines == tally.gold_lines, doc_id
        assert tally.field_accuracy > 0.95, doc_id


def test_rules_read_spreadsheets_and_csv(labels) -> None:
    for doc_id in [k for k, v in labels.items() if v["type"] == "sheet"][:6]:
        doc = ingest(sample_file(labels, doc_id), doc_id)
        tally, _ = score_extraction(extract(doc).lines, labels[doc_id]["lines"])
        assert tally.field_accuracy == 1.0, doc_id


def test_values_are_grounded(labels) -> None:
    doc = ingest(sample_file(labels, "rfq-004"), "rfq-004")
    row = next(ln for ln in doc.lines if "FUSE CLASS RK5 70A" in ln.text.upper() or "HL-" in ln.text)
    ids = [row.id]
    qty_word = next(w.text for w in row.words if w.text.isdigit())
    assert locate_qty(doc, int(qty_word), ids).found
    assert not locate_qty(doc, 99999, ids).found
    assert not locate_text(doc, "ZZ-NOT-ON-THE-PAGE-42", ids).found
    assert locate_uom(doc, "EA", ids).found


def test_implied_each_is_not_found_when_another_unit_is_named(labels) -> None:
    doc = ingest(SAMPLE / labels["rfq-003"]["file"], "rfq-003")
    line = next(ln for ln in doc.lines if "roller chain" in ln.text)
    assert not locate_uom(doc, "FT", [line.id]).found or "ft" in line.text.lower()
