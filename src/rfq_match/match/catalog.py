"""The distributor's catalog, indexed for part-number keys and canonical description tokens."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import canon_tokens, full_keys, pn_keys


@dataclass
class Item:
    sku: str
    category: str
    mfr: str
    mfr_pn: str
    description: str
    uom: str
    pack_qty: int
    alt_pns: list[str] = field(default_factory=list)
    tokens: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return f"{self.mfr} {self.mfr_pn}"


class Catalog:
    def __init__(self, items: list[Item]) -> None:
        self.items = items
        self.by_sku = {it.sku: it for it in items}
        self.by_key: dict[str, set[str]] = defaultdict(set)
        self.by_full: dict[str, set[str]] = defaultdict(set)
        self.by_token: dict[str, set[str]] = defaultdict(set)
        for it in items:
            it.tokens = canon_tokens(f"{it.description} {it.category}")
            for pn in [it.mfr_pn, it.sku, *it.alt_pns]:
                for k in pn_keys(pn):
                    self.by_key[k].add(it.sku)
                for k in full_keys(pn):
                    self.by_full[k].add(it.sku)
            for t in set(it.tokens):
                self.by_token[t].add(it.sku)
        n = len(items)
        self.idf = {t: math.log((n + 1) / (len(skus) + 0.5)) for t, skus in self.by_token.items()}
        self.keys = list(self.by_key)

    @classmethod
    def load(cls, path: Path) -> Catalog:
        with path.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        missing = {"sku", "mfr", "mfr_pn", "description", "uom"} - set(rows[0] if rows else {})
        if missing:
            raise ValueError(f"{path}: the catalog needs columns {', '.join(sorted(missing))}")
        return cls(
            [
                Item(
                    sku=r["sku"],
                    category=r.get("category", ""),
                    mfr=r["mfr"],
                    mfr_pn=r["mfr_pn"],
                    description=r["description"],
                    uom=r["uom"],
                    pack_qty=int(r.get("pack_qty") or 1),
                    alt_pns=[a for a in (r.get("alt_pns") or "").split(";") if a],
                )
                for r in rows
            ]
        )

    def idf_of(self, token: str) -> float:
        return self.idf.get(token, math.log(len(self.items) + 1))  # unseen tokens weigh the most
