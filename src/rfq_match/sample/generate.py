"""Builds the sample set: Harbor Line Supply's 5,000-item catalog and 120 labeled RFQs from 11 customers.

    uv run python -m rfq_match.sample.generate data/sample

Each RFQ is rendered in the form its customer sends (PDF form, scanned PDF, spreadsheet, ERP CSV export
or email), and labels.json records the generator's ground truth for it: every line's part number as
written, description, quantity, unit and need-by date, plus the Harbor Line SKUs that are a correct
match (none, when we don't stock it). The labels are generated, not typed in by a person.

Two batches. The first 80 (seed SEED) were the development set: the confidence model is fit on its 40
"tune" RFQs, and its 40 "test" RFQs were held out from that fit but seen while writing checks. The
second 40 (seed FRESH_SEED, split "fresh") were generated after the code, prompts and calibration were
frozen and were run once; they are the headline numbers.
"""

from __future__ import annotations

import csv
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from . import phrasing
from .items import Item, stocked_and_unstocked
from .render import (
    UOM_WORDS,
    Customer,
    Line,
    Rfq,
    fmt_date,
    write_csv,
    write_email,
    write_pdf,
    write_scan,
    write_xlsx,
)

SEED = 20261206
FRESH_SEED = 20261207
PLAN = ["pdf"] * 20 + ["scan:office"] * 14 + ["scan:fax"] * 6 + ["xlsx"] * 12 + ["csv"] * 8 + ["email"] * 20
FRESH_PLAN = ["pdf"] * 10 + ["scan:office"] * 7 + ["scan:fax"] * 3 + ["xlsx"] * 6 + ["csv"] * 4 + ["email"] * 10
MULTI_MAKER = {"bearing", "push-to-connect fitting", "tubing", "mounted bearing", "tapered bearing"}

CUSTOMERS = [
    Customer(
        "Tallis Packaging",
        "Reno, NV 89502",
        "tallispack.example",
        "Marisol Vega",
        "(775) 555-0142",
        False,
        [
            "bearing",
            "v-belt",
            "push-to-connect fitting",
            "tubing",
            "fuse",
            "contactor",
            "hex cap screw",
            "roller chain",
        ],
    ),
    Customer(
        "Gullhaven Marine Works",
        "Bellingham, WA 98225",
        "gullhaven.example",
        "Terry Okafor",
        "(360) 555-0187",
        False,
        [
            "hydraulic fitting",
            "hydraulic hose",
            "hose fitting",
            "hex cap screw",
            "hose clamp",
            "o-ring",
            "ball valve",
        ],
    ),
    Customer(
        "Kettlefield Foods",
        "Kelowna, BC V1Y 7R2",
        "kettlefield.example",
        "Anouk Belanger",
        "(250) 555-0119",
        True,
        [
            "o-ring",
            "ball valve",
            "glove",
            "mounted bearing",
            "push-to-connect fitting",
            "tubing",
            "pipe fitting",
        ],
    ),
    Customer(
        "Ferrous Point Fabrication",
        "Gary, IN 46402",
        "ferrouspoint.example",
        "Dale Kowalczyk",
        "(219) 555-0163",
        False,
        [
            "cutoff wheel",
            "flap disc",
            "drill bit",
            "glove",
            "safety glasses",
            "hex cap screw",
            "hex nut",
            "anchor",
        ],
    ),
    Customer(
        "Larchwick Plastics",
        "Erie, PA 16501",
        "larchwick.example",
        "Priya Raman",
        "(814) 555-0128",
        False,
        [
            "bearing",
            "contactor",
            "terminal",
            "wire",
            "cable tie",
            "fuse",
            "push-to-connect fitting",
            "socket head cap screw",
        ],
    ),
    Customer(
        "Copperbend Bottling",
        "Macon, GA 31201",
        "copperbend.example",
        "Luis Ortega",
        "(478) 555-0176",
        False,
        [
            "bearing",
            "v-belt",
            "roller chain",
            "o-ring",
            "glove",
            "grease fitting",
            "shaft collar",
            "retaining ring",
        ],
    ),
    Customer(
        "Ostrand Mill Services",
        "Longview, WA 98632",
        "ostrandmill.example",
        "Beth Nakamura",
        "(360) 555-0151",
        False,
        [
            "bearing",
            "tapered bearing",
            "mounted bearing",
            "hex cap screw",
            "lock nut",
            "threaded rod",
            "hydraulic fitting",
        ],
    ),
    Customer(
        "Quillmore Aggregate",
        "Tooele, UT 84074",
        "quillmore.example",
        "Wade Jessup",
        "(435) 555-0109",
        False,
        [
            "tapered bearing",
            "hydraulic hose",
            "hose fitting",
            "hydraulic fitting",
            "hex cap screw",
            "cutoff wheel",
        ],
    ),
    Customer(
        "Saltmeadow Water District",
        "Dover, DE 19901",
        "saltmeadow.example",
        "Grace Whitlock",
        "(302) 555-0133",
        False,
        [
            "ball valve",
            "pipe fitting",
            "anchor",
            "threaded rod",
            "hose clamp",
            "glove",
            "o-ring",
            "flat washer",
        ],
    ),
    Customer(
        "Pell River Electric",
        "Missoula, MT 59802",
        "pellriver.example",
        "Sam Hollister",
        "(406) 555-0190",
        False,
        ["fuse", "contactor", "terminal", "wire", "cable tie", "safety glasses", "drill bit"],
    ),
    Customer(
        "Wrenfield Cabinetry",
        "Hickory, NC 28601",
        "wrenfield.example",
        "Joan Abernathy",
        "(828) 555-0147",
        False,
        ["drill bit", "socket head cap screw", "set screw", "flap disc", "bearing", "v-belt", "lock washer"],
    ),
]

OFF_CATALOG = [
    "Freight to our dock",
    "Custom gasket per drawing D-{n} rev B",
    "Machined shaft per print 44-{n}",
    "Seal kit for customer pump model PX-{n}",
    "Shop rags, 25 lb box",
    "Labor: rebuild gearbox (quote separately)",
]


def equivalence_key(it: Item) -> tuple[object, ...]:
    return (it.category, tuple(sorted(it.attrs.items())), it.uom, it.pack_qty)


class Builder:
    def __init__(self, seed: int = SEED) -> None:
        self.rng = random.Random(seed)
        self.stocked, self.unstocked = stocked_and_unstocked()
        self.by_cat: dict[str, tuple[list[Item], list[Item]]] = {}
        for it in self.stocked:
            self.by_cat.setdefault(it.category, ([], []))[0].append(it)
        for it in self.unstocked:
            self.by_cat.setdefault(it.category, ([], []))[1].append(it)
        self.equiv: dict[tuple[object, ...], list[str]] = {}
        for it in self.stocked:
            self.equiv.setdefault(equivalence_key(it), []).append(it.sku)

    def line(self, cust: Customer, need: date | None, kind: str) -> Line:
        rng = self.rng
        roll = rng.random()
        if roll < 0.06 and kind != "email":
            text = rng.choice(OFF_CATALOG).format(n=rng.randrange(1000, 9999))
            return Line(None, text, 1, "EA", need.isoformat() if need else None, [], "off catalog", "EA")
        cat = rng.choice(cust.categories)
        stocked, unstocked = self.by_cat[cat]
        in_stock = roll >= 0.24 or not unstocked
        it = rng.choice(stocked if in_stock else unstocked)
        style = phrasing.choose_style(it, rng)
        if style == "sku" and not in_stock:
            style = None
        if not in_stock and cat in MULTI_MAKER and phrasing.brand_specific(it, style):
            style = "generic" if cat == "bearing" else None
        pn = phrasing.part_number(it, style, rng) if style else None
        desc = phrasing.describe(it, rng)
        if cat == "bearing" and pn and rng.random() < 0.6:
            desc = rng.choice(["Ball bearing", "Bearing", "Deep groove ball bearing"])
        if kind in ("pdf", "scan") and rng.random() < 0.25:
            desc = desc.upper()
        qty, uom = phrasing.quantity(it, rng)
        if phrasing.names_one_maker(it, style):
            expected = [it.sku] if in_stock else []
        else:
            expected = sorted(self.equiv.get(equivalence_key(it), []))
        upper = kind in ("pdf", "scan", "csv")
        words = UOM_WORDS[uom]
        uw = words[0] if upper else rng.choice(words[1:])
        if kind == "email" and uom == "EA" and rng.random() < 0.4:
            uw = rng.choice(["pcs", "ea"])
        return Line(
            pn,
            desc,
            qty,
            uom,
            need.isoformat() if need else None,
            expected,
            "stocked" if expected else "not stocked",
            uw,
        )

    def rfq(self, n: int, kind: str, quality: str = "") -> Rfq:
        rng = self.rng
        cust = rng.choice(CUSTOMERS)
        sent = date(2026, 11, 2) + timedelta(days=rng.randrange(0, 33))
        need = sent + timedelta(days=rng.randrange(6, 30)) if rng.random() < 0.8 else None
        count = {"email": rng.randrange(2, 8), "xlsx": rng.randrange(5, 17), "csv": rng.randrange(4, 15)}.get(
            kind, rng.randrange(4, 15)
        )
        template = rng.choice("ABC") if kind in ("pdf", "scan") else str(rng.randrange(3))
        lines = [self.line(cust, need, kind) for _ in range(count)]
        per_line_dates = (
            (kind in ("pdf", "scan") and template == "A") or kind == "csv" or (kind == "xlsx" and template in "01")
        )
        if per_line_dates and need:
            for ln in lines:
                if rng.random() < 0.2:
                    ln.need_date = (need + timedelta(days=rng.choice([-3, 7, 14]))).isoformat()
        if kind == "csv":
            for ln in lines:
                if ln.pn is None and ln.note != "off catalog":
                    ln.pn = f"{rng.randrange(100, 999)}-{rng.randrange(1000, 9999)}"  # the customer's own item number
        style = rng.randrange(3)
        need_text = fmt_date(need, cust, style) if need else ""
        if kind == "email" and need:
            need_text = rng.choice(
                [
                    need.strftime("%a %m/%d").replace(" 0", " "),
                    need.strftime("%B %d").replace(" 0", " "),
                    fmt_date(need, cust, style),
                ]
            )
        rfq_no = f"{cust.name.split()[0][:3].upper()}-{rng.randrange(10000, 99999)}"
        return Rfq(f"rfq-{n:03d}", kind, cust, rfq_no, sent, need_text, lines, template, style)


def build(out: Path) -> None:
    b = Builder()
    out.mkdir(parents=True, exist_ok=True)
    docs_dir = out / "rfqs"
    docs_dir.mkdir(exist_ok=True)
    with (out / "catalog.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sku", "category", "mfr", "mfr_pn", "description", "uom", "pack_qty", "alt_pns"])
        for it in b.stocked:
            w.writerow(
                [
                    it.sku,
                    it.category,
                    it.mfr,
                    it.mfr_pn,
                    it.description,
                    it.uom,
                    it.pack_qty,
                    ";".join(it.alt_pns),
                ]
            )

    labels: dict[str, dict[str, Any]] = {}
    write_batch(b, PLAN, 1, None, docs_dir, labels)
    write_batch(Builder(FRESH_SEED), FRESH_PLAN, len(PLAN) + 1, "fresh", docs_dir, labels)
    (out / "labels.json").write_text(json.dumps(labels, indent=1) + "\n", encoding="utf-8")
    n_lines = sum(len(v["lines"]) for v in labels.values())
    print(f"catalog: {len(b.stocked)} items; {len(labels)} RFQs, {n_lines} lines -> {out}")


def write_batch(
    b: Builder, plan: list[str], first: int, split: str | None, docs_dir: Path, labels: dict[str, dict[str, Any]]
) -> None:
    """Render one batch of RFQs. With no `split`, documents alternate tune/test within each type."""
    plan = list(plan)
    b.rng.shuffle(plan)
    seen_kind: dict[str, int] = {}
    for n, spec in enumerate(plan, start=first):
        kind, _, quality = spec.partition(":")
        r = b.rfq(n, kind, quality)
        group = "sheet" if kind in ("xlsx", "csv") else kind
        seen_kind[group] = seen_kind.get(group, 0) + 1
        doc_split = split or ("tune" if seen_kind[group] % 2 == 1 else "test")
        ext = {"pdf": "pdf", "scan": "pdf", "xlsx": "xlsx", "csv": "csv", "email": "eml"}[kind]
        path = docs_dir / f"{r.id}.{ext}"
        if kind == "pdf":
            write_pdf(r, path, b.rng)
        elif kind == "scan":
            write_scan(r, path, b.rng, quality)
        elif kind == "xlsx":
            write_xlsx(r, path, b.rng)
        elif kind == "csv":
            write_csv(r, path, b.rng)
        else:
            old = (
                [b.line(r.customer, None, "email") for _ in range(b.rng.randrange(1, 3))]
                if b.rng.random() < 0.35
                else None
            )
            write_email(r, path, b.rng, old)
        labels[r.id] = {
            "file": f"rfqs/{path.name}",
            "type": group,
            "form": spec.replace(":", " "),
            "split": doc_split,
            "customer": r.customer.name,
            "rfq_no": r.rfq_no,
            "sent": r.sent.isoformat(),
            "lines": [
                {
                    "part_number": ln.pn,
                    "description": ln.description,
                    "qty": ln.qty,
                    "uom": ln.uom,
                    "need_date": ln.need_date,
                    "expected": ln.expected,
                    "note": ln.note,
                }
                for ln in r.lines
            ],
        }


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "data/sample"))
