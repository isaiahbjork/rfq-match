"""Part numbers and descriptions in one canonical form, so a customer's words meet the catalog's.

Part numbers become a set of keys: the compact form (letters and digits only), the stem without a
maker's letter prefix, and both again with leading zeros dropped from each number group. So
"HF-6400-08-08", "6400-08-08" and "6400-8-8" share a key, and so do "TB6205-2RS1/C3" and "6205-2RS C3".

Descriptions become tokens: synonyms folded ("hex bolt" and "HHCS" are "scr hex cap"), sizes written
one way ("1 1/2", "1.5" and '1-1/2"' are "1-1/2"; "-8" hydraulic dash size is "1/2"), and a thread
spec also yields its diameter, because "3/8 x 1-1/2" means the coarse thread to anyone who orders it.
"""

from __future__ import annotations

import re

# --- part numbers ---------------------------------------------------------------------------

SUFFIX_SYNONYMS = [  # bearing seal and shield suffixes: the same part, written by different makers
    (re.compile(r"2RS1"), "2RS"),
    (re.compile(r"(?<=\d{3})2Z(?=C3$|$)"), "ZZ"),
    (re.compile(r"(?<=\d{3})2Z(?=C3)"), "ZZ"),
]


def compact(pn: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", pn.upper())


def _drop_zeros(pn: str) -> str:
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", pn)


def full_keys(pn: str | None) -> set[str]:
    """The whole part number, maker prefix included: what names one maker's item."""
    if not pn:
        return set()
    out = set()
    for variant in (pn.upper(), _drop_zeros(pn.upper())):
        c = compact(variant)
        for rx, rep in SUFFIX_SYNONYMS:
            c = rx.sub(rep, c)
        out.add(c)
    return {k for k in out if len(k) >= 4}


def pn_keys(pn: str | None) -> set[str]:
    """Every key this part number is known by. Keys shorter than 4 characters are too common to use."""
    if not pn:
        return set()
    keys: set[str] = set()
    for variant in (pn.upper(), _drop_zeros(pn.upper())):
        c = compact(variant)
        for rx, rep in SUFFIX_SYNONYMS:
            c = rx.sub(rep, c)
        keys.add(c)
        stem = re.sub(r"^[A-Z]+(?=\d)", "", c)  # TB6205ZZ -> 6205ZZ, HF64000808 -> 64000808
        keys.add(stem)
        if re.match(r"^[A-Z]+[0-9]", variant) is None and "-" in variant:
            keys.add(compact(variant.split("-", 1)[1]))  # HV-2CS-12SW -> 2CS12SW
    return {k for k in keys if len(k) >= 4}


# --- descriptions ---------------------------------------------------------------------------

DASH_INCH = {
    "2": "1/8",
    "4": "1/4",
    "6": "3/8",
    "8": "1/2",
    "10": "5/8",
    "12": "3/4",
    "16": "1",
    "20": "1-1/4",
}
DECIMAL = {
    ".125": "1/8",
    ".25": "1/4",
    ".375": "3/8",
    ".5": "1/2",
    ".625": "5/8",
    ".75": "3/4",
    ".875": "7/8",
    "1.25": "1-1/4",
    "1.5": "1-1/2",
    "1.75": "1-3/4",
    "2.5": "2-1/2",
    "2.25": "2-1/4",
    "2.75": "2-3/4",
    "3.5": "3-1/2",
    "4.5": "4-1/2",
    "5.5": "5-1/2",
}
PHRASES = [  # longest first; customer words -> catalog words
    (r"\bdeep groove ball bearings?\b", "brg ball deep grv"),
    (r"\bball bearings?\b", "brg ball"),
    (r"\bbearings?\b", "brg"),
    (r"\bdeep groove\b", "deep grv"),
    (
        r"\bhex head cap screws?\b|\bhex cap screws?\b|\bhex bolts?\b|\bhhcs\b|\bhcs\b|\bhex caps\b",
        "scr hex cap",
    ),
    (r"\bsocket head cap screws?\b|\bshcs\b", "scr soc hd cap"),
    (r"\bset screws?\b", "scr set"),
    (
        r"\bnylock nuts?\b|\bnylon insert lock nuts?\b|\block nuts? nylon insert\b|\block nuts?\b",
        "nut lock nylon ins",
    ),
    (r"\bhex nuts?\b", "nut hex"),
    (r"\bsplit lock washers?\b", "washer lock split"),
    (r"\bflat washers?\b", "washer flat"),
    (r"\bo-?rings?\b", "oring"),
    (r"\bbuna-?n?\b|\bnitrile 70\b", "nbr"),
    (r"\bviton\b", "fkm"),
    (r"\bpush[- ]to[- ]connect\b|\bpush[- ]in fittings?\b|\bpush[- ]in\b", "ptc"),
    (r"\bmale connector\b", "male conn"),
    (r"\bpolyurethane tubing\b", "tubing polyurethane"),
    (r"\bv-?belts?\b|\bv belts?\b", "belt v"),
    (r"\bcut ?off wheels?\b|\bcutoff wheels?\b", "wheel cutoff"),
    (r"\bflap discs?\b", "disc flap"),
    (r"\bjobber drills?\b|\bdrill bits?\b", "drill jobber"),
    (r"\bpillow blocks?\b", "pillow block"),
    (r"\bcrimp fittings?\b", "ftg hose crimp"),
    (r"\bhydraulic hose\b", "hose hyd"),
    (r"\bball valves?\b", "valve ball"),
    (r"\bcable ties?\b", "cable tie"),
    (r"\bring terminals?\b", "term ring"),
    (r"\bbutt splices?\b", "butt splice"),
    (r"\bspade terminals?\b", "spade"),
    (r"\bshaft collars?\b", "collar shaft"),
    (r"\bexternal retaining rings?\b|\bretaining rings?\b", "ring retaining ext"),
    (r"\bwedge anchors?\b", "anchor wedge"),
    (r"\bthreaded rods?\b", "rod threaded"),
    (r"\bhose clamps?\b", "clamp hose"),
    (r"\bgrease fittings?\b", "fitting grease"),
    (r"\bsafety glasses\b", "glasses safety"),
    (r"\bcut resistant gloves?\b", "glove cut res"),
    (r"\bnitrile gloves?\b", "glove nitrile"),
    (r"\bsocket weld\b", "socket_weld"),
    (r"\byellow zinc\b|\byel zinc\b|\byz\b", "yel zn"),
    (r"\bzinc plated\b|\bzinc\b|\bzp\b", "zn"),
    (r"\bblack oxide\b|\bblk oxide\b|\bblk ox\b", "blk ox"),
    (r"\balloy\b", "alloy blk ox"),
    (r"\b18-8 stainless\b|\b18-8 ss\b|\b316 stainless\b|\bstainless steel\b|\bstainless\b", "ss"),
    (r"\bss316\b|\b316 ss\b", "ss 316"),
    (r"\ba2-70\b", "a2"),
    (r"\bcarbon steel\b|\bcarbon stl\b", "carbon"),
    (r"\bgrade (\d)\b|\bgr (\d)\b", r"gr\1\2"),
    (r"\bclass (\d+\.\d)\b|\bcl(\d+\.\d)\b", r"cl\1\2"),
    (r"\b(\d)-?(?:pc|piece)\b", r"\1pc"),
    (r"\btype (\d+)\b|\bt(\d\d)\b", r"type\1\2"),
    (r"\b(?:bx|pk|box|pack|pkg|bag)(?: of)? ?/?(\d+)\b", r"pack\1"),
    (r"\b(\d+) ?psi\b", r"\1psi"),
    (r"\b(\d+) ?grit\b", r"\1grit"),
    (r"\b(\d+) ?mil\b", r"\1mil"),
    (r"\b(\d+) ?lb\b", r"\1lb"),
    (r"\b(\d+) ?amps?\b|\b(\d+)a\b", r"\1\2a"),
    (r"\b(\d+) ?v\b", r"\1v"),
    (r"\b(\d+) ?ft\b", r"\1ft"),
    (r"\banti-?fog\b", "antifog"),
    (r"\bfull port\b", ""),
    (r"\bthreaded\b", "fnpt"),
    (r"\bnpt\b|\bfnpt\b", "npt"),
    (r"\bzirconia\b|\bzirc\b", "zirc"),
    (r"\baluminum oxide\b|\balum ox\b", "alum_ox"),
]
PHRASES_RX = [(re.compile(p), r) for p, r in PHRASES]
TOKEN_SYNONYMS = {
    "mjic": "jic",
    "fjic": "jic",
    "morb": "orb",
    "mnpt": "npt",
    "fnpt": "npt",
    "swvl": "swivel",
    "elb": "elbow",
    "adpt": "adapter",
    "str": "straight",
    "brs": "brass",
    "galvanized": "galv",
    "galvanised": "galv",
    "black": "blk",
    "blue": "blu",
    "white": "wht",
    "green": "grn",
    "natural": "nat",
    "clear": "clr",
    "amber": "amb",
    "smoke": "smk",
    "indoor/outdoor": "io",
    "pf": "",
    "stl": "",
    "male": "",
    "female": "",
    "plain": "pl",
    "dz": "",
    "sealed": "2rs",
    "shielded": "zz",
}
STOP = {
    "for",
    "of",
    "the",
    "with",
    "and",
    "a",
    "an",
    "x",
    "in",
    "box",
    "bx",
    "pk",
    "pkg",
    "each",
    "ea",
    "per",
    "to",
    "or",
    "screw",
    "od",
    "id",
    "tube",
    "bore",
    "shaft",
    "lens",
    "size",
    "coated",
    "point",
    "split_pt",
    "135",
    "finish",
    "plated",
    "housing",
    "coil",
    "pole",
    "3p",
    "vinyl",
    "stud",
    "awg",
    "psi",
    "hose",
    "x-",
}


def _sizes(t: str) -> str:
    t = t.replace('"', " ").replace("”", " ").replace("''", " ")
    t = re.sub(r"(?<![\w\-/.])(\d{1,2}) (\d+/\d+)", r"\1-\2", t)  # 1 1/2 -> 1-1/2, but not GR8 1/4 or -06 3/8
    t = re.sub(
        r"(?<![\d.\-])(\d*\.\d+)(?![\d.])",
        lambda m: DECIMAL.get(m.group(1).lstrip("0") if m.group(1).startswith("0.") else m.group(1), m.group(1)),
        t,
    )
    t = re.sub(r"(\d)\s*x\s*(\d|-|m\d|#)", r"\1 x \2", t)  # 3/8-16x1-1/2 -> 3/8-16 x 1-1/2
    t = re.sub(r"\b(m\d+)x(\d)", r"\1 x \2", t)
    t = re.sub(
        r"(?<![\w/])-(\d{1,2})\b(?!/)", lambda m: DASH_INCH.get(str(int(m.group(1))), m.group(0)), t
    )  # -8 -> 1/2
    t = re.sub(r"(\d+)\s*mm\b", r"\1mm", t)
    t = re.sub(r"(?<![\w/.])(?:as568-|2-|-)(\d{3})\b", r"dash\1", t)
    t = re.sub(r"\b([ab])-(\d{2,3})\b", r"\1\2", t)  # B-104 -> b104  # o-ring dash: AS568-214, 2-214, -214
    return t


# words that name a material, finish, grade, seal, color or coating: an item without one the customer wrote
# is a different item, whatever the rest of the description says
SPEC_WORDS = {
    "ss",
    "brass",
    "galv",
    "carbon",
    "zn",
    "yel",
    "blk",
    "pl",
    "nbr",
    "fkm",
    "epdm",
    "silicone",
    "2rs",
    "zz",
    "c3",
    "gr2",
    "gr5",
    "gr8",
    "cl8.8",
    "cl10.9",
    "a2",
    "antifog",
    "clr",
    "amb",
    "smk",
    "io",
    "blu",
    "wht",
    "red",
    "grn",
    "nat",
    "swivel",
    "zirc",
    "ceramic",
    "alum_ox",
    "cobalt",
    "tin",
    "socket_weld",
    "2pc",
    "3pc",
    "stainless",
    "iron",
    "polyurethane",
}

PAIR_PREFIX = "pair:"  # an ordered size pair; ranks candidates, but is not a size of its own
SIZE = r"(m\d+(?:-[\d.]+)?|\d+(?:-\d+/\d+|/\d+)?(?:-\d+)?(?:mm)?)"
PAIR = re.compile(SIZE + r"(?:\s+(?:tube|od|hose))?\s+x\s+" + SIZE + r"(?![\w/])")


def canon_tokens(text: str) -> list[str]:
    t = text.lower()
    t = _sizes(t)
    for rx, rep in PHRASES_RX:
        t = rx.sub(rep, t)
    # order matters in "3/8 tube x 1/4 NPT" and "-6 x -8": keep each pair as one token too
    out: list[str] = [
        f"{PAIR_PREFIX}{m.group(1).removesuffix('mm')}x{m.group(2).removesuffix('mm')}" for m in PAIR.finditer(t)
    ]
    for raw in re.split(r"[\s,;()]+", t):
        tok = raw.strip(".:#'*")
        if not tok or tok in STOP or tok.startswith("bx/") or tok.startswith("pk/"):
            continue
        if tok.endswith("mm") and re.fullmatch(r"\d+mm", tok):
            out.append(tok[:-2])  # M10 x 40mm and M10x40 both say 40
            continue
        tok = TOKEN_SYNONYMS.get(tok, tok)
        if not tok:
            continue
        out.append(tok)
        if tok.startswith("dash"):
            out.append(tok[4:])  # an o-ring dash size is often written bare: "O-RING 281 VITON"
        m = re.fullmatch(r"((?:\d+-)?\d+/\d+|\d+)-(\d{2})", tok)
        if m and int(m.group(2)) >= 8:  # 3/8-16 also says 3/8
            out.append(m.group(1))
        m = re.fullmatch(r"(m\d+)-[\d.]+", tok)
        if m:
            out.append(m.group(1))  # M10-1.5 also says M10
    return out
