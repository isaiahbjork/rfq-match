from __future__ import annotations

import json

import pytest

from rfq_match.match.confidence import Calibration, fit, pick_threshold
from rfq_match.match.normalize import canon_tokens, pn_keys
from rfq_match.match.pick import RulesPicker
from rfq_match.match.retrieve import candidates, margin, tie_group
from rfq_match.pipeline import order_for


def test_part_number_keys_meet() -> None:
    assert pn_keys("TB6205-2RS1/C3") & pn_keys("6205-2RS C3")
    assert pn_keys("HF-6400-08-08") & pn_keys("6400-8-8")
    assert pn_keys("DS-2214-V75") & pn_keys("2-214-V75")
    assert not pn_keys("6205-2RS") & pn_keys("6205-ZZ")


def test_customer_words_become_catalog_words() -> None:
    a = set(canon_tokens('3/8-16 x 1 1/2" hex bolt grade 8 yellow zinc'))
    b = set(canon_tokens("SCR HEX CAP 3/8-16 X 1-1/2 GR8 YEL ZN BX/100"))
    assert {"scr", "hex", "cap", "3/8-16", "1-1/2", "gr8", "yel", "zn"} <= a & b
    assert "1/2" in canon_tokens("-8 JIC tee")  # hydraulic dash size
    assert "m10" in canon_tokens("M10x40 HCS 8.8")


def test_candidates_find_the_item(catalog) -> None:
    top = candidates(catalog, None, "3/8-16 x 1-1/2 hex cap screw grade 8 yellow zinc")[0]
    assert catalog.by_sku[top.sku].mfr_pn == "C8-0616-0150-YZ"
    top = candidates(catalog, "4L420", "v belt")[0]
    assert catalog.by_sku[top.sku].mfr_pn == "A40"  # cross-reference number


def test_neighbor_size_is_marked_missing(catalog) -> None:
    cands = candidates(catalog, None, "hex cap screw 3/8-16 x 1-5/8 grade 8 yellow zinc")  # 1-5/8 is not stocked
    assert all("1-5/8" in c.missing_numbers for c in cands)


def test_makers_of_the_same_part_tie(catalog) -> None:
    from collections import Counter

    stocked = Counter(it.description for it in catalog.items if it.category == "bearing")
    desc = next(d for d, n in sorted(stocked.items()) if n >= 2 and " 2RS " in d)  # a size two makers stock
    number = desc.split()[4]
    cands = candidates(catalog, f"{number}-2RS", "ball bearing")
    group = tie_group(catalog, cands)
    assert len(group) >= 2 and len({catalog.by_sku[s].mfr for s in group}) == len(group)
    assert margin(catalog, cands) > 0  # the lead over the next different part


def test_rules_picker_says_no_match_for_a_missing_size(catalog) -> None:
    from rfq_match.match.pick import LineQuery

    q = LineQuery(
        1,
        None,
        "hex cap screw 3/8-16 x 1-5/8 grade 8 yellow zinc",
        10,
        "EA",
        "",
        candidates(catalog, None, "hex cap screw 3/8-16 x 1-5/8 grade 8 yellow zinc"),
    )
    pick = RulesPicker(catalog).pick("t", [q])[1]
    assert pick.sku is None and "1-5/8" in pick.reason


def test_threshold_is_the_lowest_score_at_target_precision() -> None:
    scores = [0.99, 0.95, 0.9, 0.85, 0.8, 0.7]
    right = [True, True, True, True, False, True]
    t, precision, share = pick_threshold(scores, right, target=0.99)
    assert t == 0.85 and precision == 1.0 and share == pytest.approx(4 / 6, abs=1e-3)


def test_fit_and_score_round_trip(tmp_path) -> None:
    xs = [
        {
            "pn_exact": float(i % 2),
            "pn_fuzzy": 0.5,
            "coverage": i / 40,
            "precision": 0.5,
            "missing_numbers": 0.0,
            "margin": i / 80,
            "agrees": 1.0,
            "grounded": 1.0,
            "has_pn": 1.0,
            "ocr_floor": 1.0,
            "pn_corrected": 0.0,
        }
        for i in range(40)
    ]
    ys = [i > 12 for i in range(40)]
    cal = fit("test", xs, ys)
    assert cal.score(xs[39]) > cal.score(xs[0])
    cal.save(tmp_path / "c.json")
    assert Calibration.load(tmp_path / "c.json").score(xs[5]) == pytest.approx(cal.score(xs[5]))
    stale = json.loads((tmp_path / "c.json").read_text())
    stale["features"] = stale["features"][:-2]
    (tmp_path / "c.json").write_text(json.dumps(stale))
    with pytest.raises(ValueError, match="run `rfq-match tune`"):
        Calibration.load(tmp_path / "c.json")  # weights fit on other signals are refused, not misapplied


def test_orders_convert_to_the_selling_unit(catalog) -> None:
    box = next(it for it in catalog.items if it.uom == "BX" and it.pack_qty == 100)
    o = order_for(250, "EA", catalog, box.sku)
    assert o is not None and (o.qty, o.uom) == (3, "BX") and "rounded up" in o.note
    o = order_for(2, "BX", catalog, box.sku)
    assert o is not None and (o.qty, o.note) == (2, "")
