"""Candidates for one RFQ line: part-number keys first, then canonical description tokens.

Each candidate carries the signals the confidence model uses, so a reviewer can see why it ranked
where it did: an exact key hit, how much of the line's description it accounts for (IDF-weighted),
how much of the item's own description the line confirms, and which of the line's numbers it lacks.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from rapidfuzz import fuzz, process

from .catalog import Catalog, Item
from .normalize import PAIR_PREFIX, SPEC_WORDS, canon_tokens, full_keys, pn_keys

TOP_K = 5
MAX_ITEMS_PER_KEY = 3
NUMERIC = re.compile(r"\d")


@dataclass
class Candidate:
    sku: str
    score: float  # the ranking score
    pn_exact: bool
    pn_fuzzy: float  # 0-1, best similarity of the line's part number to any of the item's keys
    coverage: float  # share of the line's description weight this item matches
    precision: float  # share of the item's description weight the line confirms
    missing_numbers: list[str]  # sizes and specs in the line's description that this item does not have
    missing_specs: list[str] = field(default_factory=list)  # material, finish, grade or seal words it lacks

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _same_item(a: Item, b: Item) -> bool:
    """Two makers' versions of one part: same description words, same pack."""
    return sorted(a.tokens) == sorted(b.tokens) and a.uom == b.uom and a.pack_qty == b.pack_qty


def candidates(cat: Catalog, part_number: str | None, description: str | None, k: int = TOP_K) -> list[Candidate]:
    keys = pn_keys(part_number)
    exact: set[str] = set()
    for key in keys:
        hits = cat.by_key.get(key, set())
        if len(hits) <= MAX_ITEMS_PER_KEY:  # "0604" names a dozen fittings; that is not a part-number match
            exact |= hits
    full: set[str] = set()
    for key in full_keys(part_number):
        full |= cat.by_full.get(key, set())
    fuzzy: dict[str, float] = {}
    for key in keys:
        for match, score, _ in process.extract(key, cat.keys, scorer=fuzz.ratio, limit=8, score_cutoff=80):
            for sku in cat.by_key[match]:
                fuzzy[sku] = max(fuzzy.get(sku, 0.0), score / 100)
    desc_set = set(canon_tokens(description or ""))
    line_set = desc_set | set(canon_tokens(part_number or ""))
    weight = sum(cat.idf_of(t) for t in sorted(line_set)) or 1.0
    # every iteration below is in sorted order: set order changes with PYTHONHASHSEED, and a recorded
    # run must see the same candidates on every machine
    pool: dict[str, float] = {}
    for t in sorted(line_set):
        for sku in sorted(cat.by_token.get(t, ())):
            pool[sku] = pool.get(sku, 0.0) + cat.idf_of(t)
    shortlist = sorted(pool, key=lambda k: (-round(pool[k], 6), k))[:60]
    exact |= full
    found = set(shortlist) | exact | set(fuzzy)
    out = []
    for sku in sorted(found):
        it = cat.by_sku[sku]
        item_set = set(it.tokens)
        shared = sorted(line_set & item_set)
        coverage = sum(cat.idf_of(t) for t in shared) / weight
        item_weight = sum(cat.idf_of(t) for t in sorted(item_set)) or 1.0
        precision = sum(cat.idf_of(t) for t in shared) / item_weight
        lacking = sorted(t for t in desc_set - item_set if NUMERIC.search(t) and not _in_pn(t, it))
        missing = [t for t in lacking if not t.startswith(PAIR_PREFIX)]  # a size pair in another order ranks lower,
        # but it is not a size the item lacks: its sizes are checked one by one
        pn_exact = sku in exact
        pn_fuzzy = 1.0 if pn_exact else fuzzy.get(sku, 0.0)
        # the whole part number (maker prefix included) beats a shared stem: TB6205-2RS names Tamsen's
        pn_bonus = 0.7 if sku in full else 0.55 if pn_exact else 0.3 * max(0.0, pn_fuzzy - 0.8) / 0.2
        score = 0.65 * coverage + 0.35 * precision + pn_bonus
        score -= 0.08 * len(lacking)
        specs = sorted(t for t in desc_set & SPEC_WORDS if t not in item_set)
        out.append(
            Candidate(
                sku,
                round(score, 4),
                pn_exact,
                round(pn_fuzzy, 3),
                round(coverage, 3),
                round(precision, 3),
                missing,
                specs,
            )
        )
    out.sort(key=lambda c: (-c.score, c.sku))
    return out[:k]


def _in_pn(token: str, it: Item) -> bool:
    """A part number the customer wrote is in the line's text; it is not a size the item lacks."""
    key = re.sub(r"[^0-9a-z]", "", token)
    return bool(key) and any(key in re.sub(r"[^0-9a-z]", "", p.lower()) for p in [it.mfr_pn, it.sku, *it.alt_pns])


def tie_group(cat: Catalog, cands: list[Candidate]) -> list[str]:
    """The top candidate and any other maker's identical part among the candidates (a whole part number can
    lift one maker's version a little higher; it is still the same part)."""
    if not cands:
        return []
    top = cat.by_sku[cands[0].sku]
    return [c.sku for c in cands if _same_item(cat.by_sku[c.sku], top)]


def margin(cat: Catalog, cands: list[Candidate]) -> float:
    """How far the top candidate leads the best candidate that is a different part."""
    if not cands:
        return 0.0
    top = cat.by_sku[cands[0].sku]
    rest = [c for c in cands[1:] if not _same_item(cat.by_sku[c.sku], top)]
    return round(cands[0].score - (rest[0].score if rest else 0.0), 4)
