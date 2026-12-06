"""Extracted line items. Every field keeps the source words it was read from, so the review screen can
draw it as a box on the page, and a value the source does not contain is flagged instead of trusted."""

from __future__ import annotations

from pydantic import BaseModel, Field

UOMS = ("EA", "BX", "PK", "FT", "RL", "PR")
UOM_WORDS = {
    "EA": ["ea", "each", "pc", "pcs", "piece", "pieces", "ct"],
    "BX": ["bx", "box", "boxes"],
    "PK": ["pk", "pkg", "pack", "packs", "package", "packages"],
    "FT": ["ft", "feet", "foot", "lf"],
    "RL": ["rl", "roll", "rolls"],
    "PR": ["pr", "pair", "pairs"],
}
UOM_OF = {w: u for u, ws in UOM_WORDS.items() for w in ws} | {u.lower(): u for u in UOMS}


def normalize_uom(word: str | None) -> str | None:
    if not word:
        return None
    return UOM_OF.get(word.strip(" .,()").lower())


class Ref(BaseModel):
    line: int
    word: int


class FieldValue(BaseModel):
    value: str | int | None = None
    refs: list[Ref] = Field(default_factory=list)  # the words this value was read from
    found: bool = True  # False: the extractor gave a value that is not in its cited source
    printed: str | None = None  # set when the source only nearly matches: the text actually on the page


class ExtractedLine(BaseModel):
    n: int
    source_lines: list[int]
    part_number: FieldValue
    description: FieldValue
    qty: FieldValue
    uom: FieldValue
    need_date: FieldValue

    def fields(self) -> dict[str, FieldValue]:
        return {
            "part_number": self.part_number,
            "description": self.description,
            "qty": self.qty,
            "uom": self.uom,
            "need_date": self.need_date,
        }

    @property
    def grounded(self) -> bool:
        return all(f.found for f in self.fields().values())


class Extraction(BaseModel):
    doc_id: str
    extractor: str  # "rules" or the model id
    lines: list[ExtractedLine]
    rfq_no: str | None = None
    notes: list[str] = Field(default_factory=list)
