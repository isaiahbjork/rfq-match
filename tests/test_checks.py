"""The checks between a model's output and the quote: grounding, the second read, pack sizes, skipped rows,
the strict scorer, and the guards around spending and the review store."""

from __future__ import annotations

import json
from email.message import EmailMessage

import pytest

from rfq_match.doc import Document, Page, TextLine, Word
from rfq_match.evaluate import field_correct, in_words, part_number_read
from rfq_match.extract.locate import locate_qty, locate_text
from rfq_match.extract.model import ExtractedLine, Extraction, FieldValue, Ref
from rfq_match.extract.rules import qty_column
from rfq_match.ingest import ingest_all
from rfq_match.llm import LLM, BudgetExceeded, LLMError
from rfq_match.pipeline import corrected_part_number, qty_is_pack_size, second_read, uncited_rows
from rfq_match.report import wilson
from rfq_match.store import ReviewError, Reviews


def _doc(rows: list[list[tuple[str, float]]], kind: str = "pdf", conf: float | None = None) -> Document:
    lines = [
        TextLine(
            id=i,
            page=1,
            words=[Word(text=t, x0=x, y0=i * 12, x1=x + 6 * len(t), y1=i * 12 + 9, conf=conf) for t, x in r],
        )
        for i, r in enumerate(rows)
    ]
    return Document(
        id="t", path="t.pdf", kind=kind, pages=[Page(number=1, width=600, height=800, units="pt")], lines=lines
    )


TABLE = [
    [("Line", 40), ("Qty", 80), ("UOM", 120), ("Part", 160), ("Number", 186), ("Description", 300)],
    [("3", 40), ("10", 80), ("EA", 120), ("6205-2RS", 160), ("Ball", 300), ("bearing", 330)],
]


def test_quantity_must_sit_in_the_quantity_column() -> None:
    doc = _doc(TABLE)
    in_qty = qty_column(doc)
    assert in_qty is not None
    assert locate_qty(doc, 10, [1], in_qty).found
    assert not locate_qty(doc, 3, [1], in_qty).found  # 3 is the line number, not a quantity
    assert locate_qty(doc, 3, [1]).found  # without the header it would have grounded


def test_a_is_not_a_dozen() -> None:
    doc = _doc([[("need", 0), ("a", 30), ("gasket", 40), ("kit", 90)], [("a", 0), ("dozen", 10), ("o-rings", 60)]])
    assert not locate_qty(doc, 12, [0]).found
    assert locate_qty(doc, 12, [1]).found


def test_a_number_next_to_a_unit_wins() -> None:
    doc = _doc([[("6205", 0), ("bearings,", 40), ("4", 100), ("ea", 110)]])
    ref = locate_qty(doc, 4, [0]).refs[0]
    assert doc.lines[0].words[ref.word].text == "4"


def test_a_corrected_part_number_keeps_what_the_page_says() -> None:
    doc = _doc([[("HC-R2EJX-0404", 0), ("hose", 120), ("crimp", 160)]], kind="scan", conf=91)
    fv = locate_text(doc, "HC-R2FJX-0404", [0], exact=True)
    assert fv.found and fv.printed == "HC-R2EJX-0404"
    assert locate_text(doc, "HC-R2EJX-0404", [0], exact=True).printed is None
    line = _line(part_number=fv)
    assert "the page reads 'HC-R2EJX-0404'" in corrected_part_number(line)[0]


def _line(**fields: FieldValue) -> ExtractedLine:
    base = {k: FieldValue() for k in ("part_number", "description", "qty", "uom", "need_date")}
    return ExtractedLine(n=1, source_lines=[0], **{**base, **fields})


def test_box_quantity_equal_to_the_pack_size_is_questioned() -> None:
    doc = _doc([[("100", 0), ("x", 20), ("Nitrile", 30), ("gloves,", 80), ("box", 130), ("of", 150), ("100", 165)]])
    line = _line(qty=FieldValue(value=100), uom=FieldValue(value="BX"))
    assert qty_is_pack_size(doc, line)
    assert not qty_is_pack_size(doc, _line(qty=FieldValue(value=100), uom=FieldValue(value="EA")))
    assert not qty_is_pack_size(doc, _line(qty=FieldValue(value=2), uom=FieldValue(value="BX")))


class _Reads:
    def __init__(self, reads: list[str]) -> None:
        self.reads = reads

    def read(self, page: int, box: tuple[float, float, float, float]) -> list[str]:
        return self.reads


def test_second_read_flags_only_when_both_rereads_disagree() -> None:
    doc = _doc([[("400", 0), ("EA", 40), ("hose", 80)]], kind="scan", conf=89)
    line = _line(qty=FieldValue(value=400, refs=[Ref(line=0, word=0)]))
    assert second_read(_Reads(["100", "100"]), doc, line) == ["a second OCR read of the quantity says 100, not 400"]  # type: ignore[arg-type]
    assert second_read(_Reads(["", "400"]), doc, line) == []  # type: ignore[arg-type]
    assert second_read(_Reads(["", ""]), doc, line) == ["a second OCR read could not confirm the quantity 400"]  # type: ignore[arg-type]
    assert second_read(None, doc, line) == []


def test_rows_no_line_cites_are_reported() -> None:
    doc = _doc(TABLE + [[("4", 40), ("2", 80), ("EA", 120), ("6206-2Z", 160), ("Bearing", 300)]])
    one = _line(qty=FieldValue(value=10))
    ex = Extraction(doc_id="t", extractor="claude-haiku-5-5", lines=[one.model_copy(update={"source_lines": [1]})])
    warnings = uncited_rows(doc, ex)
    assert len(warnings) == 1 and warnings[0].startswith("L2 ")
    ex.lines.append(one.model_copy(update={"n": 2, "source_lines": [2]}))
    assert uncited_rows(doc, ex) == []


def test_scorer_is_strict_about_numbers_and_dropped_words() -> None:
    gold = 'Pillow block 1-1/4" bore, set screw'
    assert field_correct("description", 'Pillow block 1-1/4" bore set screw', gold)
    assert not field_correct("description", 'Pillow block 4-1/4" bore, set screw', gold)
    assert not field_correct("description", "Bearing", "Deep groove ball bearing 6205 2RS C3")
    assert not field_correct("description", "Hex cap screw GR5 1/2-13 x 2", "Hex cap screw GR8 1/2-13 x 2")
    assert in_words("6205 2RS", "Ball bearing 6205 2RS C3") and not in_words("62", "Ball bearing 6205 2RS C3")
    assert not part_number_read("62", "", None, "Ball bearing 6205-2RS")


def test_wilson_interval() -> None:
    lo, hi = wilson(218, 218) or (0, 0)
    assert hi == 1.0 and 0.98 < lo < 0.985


def test_an_unknown_price_cannot_slip_past_the_cap(tmp_path) -> None:
    llm = LLM("live", tmp_path, max_usd=1)
    with pytest.raises(LLMError, match="no price for claude-future"):
        llm.json("d.s", model="claude-future", system="s", user="u", schema={}, effort="low")


def test_budget_is_reserved_before_the_call(tmp_path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        LLM,
        "_call",
        lambda self, r: calls.append(r) or ({}, {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}, "m"),
    )
    llm = LLM("live", tmp_path, max_usd=0.05)  # one Sonnet call may write 16,000 tokens: $0.16 worst case
    with pytest.raises(BudgetExceeded, match="could pass"):
        llm.json("d.s", model="claude-sonnet-5-5", system="s", user="u", schema={}, effort="low")
    assert calls == []


def test_added_lines_and_the_decision_log(tmp_path) -> None:
    r = Reviews(tmp_path / "r.db")
    with pytest.raises(ReviewError, match="added line"):
        r.save("run", "d", 9, "add", None, {"description": "Bearing"}, "Dana")
    r.save("run", "d", 9, "add", None, {"description": "Bearing 6206", "qty": 2, "uom": "EA"}, "Dana")
    r.save("run", "d", 9, "change", "HL-100001", {"description": "Bearing 6206", "qty": 2, "uom": "EA"}, "Lee")
    assert r.added("run", "d")[0]["action"] == "add" and r.added("run", "d")[0]["sku"] == "HL-100001"
    r.save("run", "d", 9, "reset", None, {}, "Lee")
    assert r.added("run", "d") == []
    assert [x["action"] for x in r.log("run")] == ["add", "change", "reset"]  # nothing in the log is overwritten


def test_email_attachments_become_documents(tmp_path) -> None:
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Date"] = "buyer@plant.example", "RFQ attached", "Tue, 01 Dec 2026 09:00:00 -0700"
    msg.set_content("Please quote the attached list.\nThanks")
    csv = "Line,Qty,UOM,Part Number,Description\n1,4,EA,6205-2RS,Ball bearing\n"
    msg.add_attachment(csv.encode(), maintype="text", subtype="csv", filename="rfq list.csv")
    msg.add_attachment(b"\x89PNG", maintype="image", subtype="png", filename="logo.png")
    eml = tmp_path / "m.eml"
    eml.write_bytes(bytes(msg))
    docs = ingest_all(eml, "m", None, tmp_path / "att")
    assert [d.id for d in docs] == ["m", "m~rfq-list"]
    child = docs[1]
    assert child.kind == "csv" and child.parent == "m" and child.sent == "2026-12-01"
    assert "Please quote the attached list." in (child.context or "")
    assert json.dumps(child.model_dump()).count("6205-2RS") == 1


def test_site_build_never_deletes_a_folder_it_did_not_make(tmp_path) -> None:
    from rfq_match.site import SiteError, build

    (tmp_path / "notes.txt").write_text("mine")
    with pytest.raises(SiteError, match="not an rfq-match site"):
        build(None, [], tmp_path)  # type: ignore[arg-type]
    assert (tmp_path / "notes.txt").exists()


def test_kept_tapes_do_not_count_against_the_cap(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        LLM, "_call", lambda self, r: ({"a": 1}, {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0001}, "m")
    )
    tape = {
        "key": "old.s",
        "request_hash": "x",
        "request": {},
        "output": {},
        "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 5.0},
    }
    llm = LLM("record", tmp_path, max_usd=0.5)
    (tmp_path / "old.s.json").write_text(json.dumps(tape))
    llm._track("claude-haiku-5-5", tape["usage"])  # what a kept tape adds to the run's reported cost
    llm.json("new.s", model="claude-haiku-5-5", system="s", user="u", schema={}, effort="low")  # still allowed
    assert llm.new_spend == 0.0001 and llm.spent > 5


def test_a_part_number_must_cover_whole_words() -> None:
    doc = _doc([[("6205-2RS", 0), ("C3", 60), ("bearing", 90)]])
    fv = locate_text(doc, "6205", [0], exact=True)  # the seal suffix dropped
    assert fv.found and fv.printed == "6205-2RS"
    assert locate_text(doc, "6205-2RS C3", [0], exact=True).printed is None


def test_an_unreadable_file_is_recorded_and_the_batch_goes_on(tmp_path, catalog, labels) -> None:
    from rfq_match.match.pick import RulesPicker
    from rfq_match.pipeline import RulesExtractor, run

    from .conftest import SAMPLE

    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.7 not really")
    files = [("broken", bad), ("rfq-003", SAMPLE / labels["rfq-003"]["file"])]
    r = run("t", files, catalog, RulesExtractor(), RulesPicker(catalog), None, SAMPLE / "ocr")
    assert [d.doc.id for d in r.docs] == ["rfq-003"]
    assert [f.file for f in r.failures] == ["broken.pdf"]


def test_a_billed_call_that_fails_still_counts(tmp_path, monkeypatch) -> None:
    def cut_off(self, request):
        err = LLMError("hit max_tokens")
        err.usage = {"input_tokens": 10, "output_tokens": 16000, "cost_usd": 0.16}
        raise err

    monkeypatch.setattr(LLM, "_call", cut_off)
    llm = LLM("live", tmp_path, max_usd=1)
    with pytest.raises(LLMError):
        llm.json("d.s", model="claude-sonnet-5-5", system="s", user="u", schema={}, effort="low")
    assert llm.new_spend == 0.16 and llm.usage["claude-sonnet-5-5"].calls == 1
