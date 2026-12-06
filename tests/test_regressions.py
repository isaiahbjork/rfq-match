"""One test per miss found while building this; tests/regressions.json describes each (the site lists them)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from rfq_match.doc import Document, Page, TextLine, Word
from rfq_match.extract.locate import _as_int, locate_date
from rfq_match.extract.rules import _header_cells, _header_field, extract
from rfq_match.match.normalize import canon_tokens
from rfq_match.match.pick import PICK_SCHEMA
from rfq_match.match.retrieve import candidates
from rfq_match.pipeline import Order, pack_overshoot, part_number_conflict

HERE = Path(__file__).parent


def test_every_regression_has_a_test() -> None:
    names = {name for name in globals() if name.startswith("test_")}
    for r in json.loads((HERE / "regressions.json").read_text()):
        assert r["test"].split("::")[1] in names, r["id"]


def test_grade_then_thread() -> None:
    toks = canon_tokens("NUT HEX FIN GR8 1/4-20 YEL ZN")
    assert "gr8" in toks and "1/4-20" in toks


def test_dash_then_inch() -> None:
    toks = canon_tokens("HOSE HYD 100R2AT -06 3/8 ID 4000PSI")
    assert "3/8" in toks and "3/8-3/8" not in toks


def test_frame_then_bore() -> None:
    toks = canon_tokens("BRG PILLOW BLOCK 205 7/8 BORE SET SCREW CAST IRON")
    assert "205" in toks and "7/8" in toks and "205-7/8" not in toks


def _email(lines: list[str]) -> Document:
    text_lines = [
        TextLine(id=i, page=1, words=[Word(text=w, x0=0, y0=i, x1=len(w), y1=i + 1) for w in line.split()])
        for i, line in enumerate(lines)
    ]
    return Document(
        id="t",
        path="t.eml",
        kind="email",
        pages=[Page(number=1, width=80, height=len(lines), units="char")],
        lines=text_lines,
    )


def test_phone_extension() -> None:
    doc = _email(
        [
            "From: x",
            "Subject: y",
            "Date: z",
            "Need a quote on:",
            "- 4 ea 6205-2RS bearings",
            "Thanks,",
            "Terry",
            "(360) 555-0187 ext 118",
        ]
    )
    ex = extract(doc)
    assert [ln.qty.value for ln in ex.lines] == [4]


def test_header_phrases() -> None:
    words = [
        Word(text=t, x0=x, y0=0, x1=x + 18, y1=10)
        for t, x in [
            ("Line", 51),
            ("Qty", 81),
            ("UOM", 117),
            ("Part", 153),
            ("Number", 174),
            ("Description", 257),
            ("Need", 487),
            ("By", 510),
        ]
    ]
    cells = _header_cells(TextLine(id=0, page=1, words=words))
    assert [_header_field(t) for t, _ in cells] == ["line", "qty", "uom", "part_number", "description", "need_date"]


def test_number_word() -> None:
    assert _as_int("six.") == 6 and _as_int("12x") == 12 and _as_int("(4)") == 4


def test_date_in_cell() -> None:
    doc = Document(
        id="t",
        path="t.xlsx",
        kind="xlsx",
        pages=[Page(number=1, width=3, height=3, units="cell")],
        lines=[
            TextLine(id=0, page=1, words=[Word(text="All items required by 12/19/2026", x0=0, y0=0, x1=1, y1=1)]),
            TextLine(
                id=1,
                page=1,
                words=[Word(text="Bearing", x0=0, y0=1, x1=1, y1=2), Word(text="4", x0=1, y0=1, x1=2, y1=2)],
            ),
        ],
    )
    assert locate_date(doc, "2026-12-19", [1]).found


def test_full_part_number(catalog) -> None:
    top = candidates(catalog, "UCP207-22-SS", "1-3/8 PILLOW BLOCK, 207 SERIES, STAINLESS HOUSING")[0]
    assert catalog.by_sku[top.sku].mfr_pn == "UCP207-22-SS"


def test_size_order(catalog) -> None:
    top = candidates(catalog, None, 'Push-to-connect male elbow 3/8" tube x 1/4 NPT')[0]
    assert "3/8 TUBE X 1/4 NPT" in catalog.by_sku[top.sku].description


def test_galvanized() -> None:
    assert "galv" in canon_tokens("3/8 NPT galvanized nipple") and "galv" in canon_tokens("FTG PIPE GALV 150# NIPPLE")


def test_near_miss_part_number(catalog) -> None:
    open_6003 = next(it.sku for it in catalog.items if it.mfr_pn == "TB6003")
    assert part_number_conflict(catalog, "600322", open_6003)
    internal = next(it.sku for it in catalog.items if it.mfr_pn == "RG-NIT6-S")
    assert not part_number_conflict(catalog, "375-5069", internal)  # the customer's own item number


def test_pack_overshoot() -> None:
    assert pack_overshoot(Order(qty=1, uom="RL", note="200 FT = 1 RL of 500, rounded up"), 200)
    assert not pack_overshoot(Order(qty=3, uom="BX", note="250 EA = 3 BX of 100, rounded up"), 250)


def test_missing_material(catalog) -> None:
    cands = candidates(catalog, None, "-8 x -6 90 elbow JIC x NPT stainless")
    steel = next(c for c in cands if not catalog.by_sku[c.sku].mfr_pn.endswith("-SS"))
    assert "ss" in steel.missing_specs
    props = list(PICK_SCHEMA["properties"]["picks"]["items"]["properties"])  # type: ignore[index]
    assert props.index("reason") < props.index("sku")


def test_hash_seed_order() -> None:
    code = (
        "from pathlib import Path; from rfq_match.match.catalog import Catalog; from rfq_match.match.retrieve import candidates;"
        "c = Catalog.load(Path('data/sample/catalog.csv'));"
        "print([x.sku for x in candidates(c, None, 'Hex cap screw 3/8-16 x 1 grade 5 zinc', k=5)])"
    )
    root = HERE.parent
    outs = {
        subprocess.run(
            [sys.executable, "-c", code],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        ).stdout
        for seed in ("1", "2")
    }
    assert len(outs) == 1
