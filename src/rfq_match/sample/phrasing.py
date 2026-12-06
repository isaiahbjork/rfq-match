"""How customers write a line, as opposed to how the catalog does.

`describe(item, rng)` returns the description in a customer's words, and `part_number(item, style, rng)`
returns the part number as a customer might type it: exact, with different separators, without the
maker's prefix, as a cross-reference number, as our own SKU from an old quote, or not at all.
"""

from __future__ import annotations

import random
import re

from .items import Item

INCH_FINISH = {
    "ZP": ["zinc", "zinc plated", "ZP"],
    "YZ": ["yellow zinc", "yel zinc", "YZ"],
    "PL": ["plain", "plain finish"],
    "SS": ["18-8 stainless", "stainless", "SS"],
    "BO": ["black oxide", "blk oxide", "alloy"],
}
SEAL_WORDS = {
    "open": ["open"],
    "ZZ": ["ZZ", "2Z", "shielded", "double shielded"],
    "2RS": ["2RS", "2RS1", "sealed", "rubber sealed"],
}
MAT_WORDS = {
    "N70": ["buna-n 70", "buna 70", "NBR 70", "nitrile 70"],
    "V75": ["viton 75", "FKM 75", "viton"],
    "E70": ["EPDM 70", "EPDM"],
    "S70": ["silicone 70", "silicone"],
}
COARSE_TPI = {"1/4": "20", "5/16": "18", "3/8": "16", "7/16": "14", "1/2": "13", "5/8": "11", "3/4": "10"}
FRACTION_DEC = {
    "1/4": ".25",
    "1/2": ".5",
    "3/4": ".75",
    "1-1/2": "1.5",
    "1-1/4": "1.25",
    "2-1/2": "2.5",
    "1/8": ".125",
}


def _pick(rng: random.Random, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


def _len(length: str, rng: random.Random) -> str:
    """Customers write 1-1/2 as '1-1/2', '1 1/2' or '1.5'."""
    roll = rng.random()
    if roll < 0.25 and " " not in length and "-" in length:
        return length.replace("-", " ")
    if roll < 0.4 and length in FRACTION_DEC:
        return FRACTION_DEC[length]
    return length


def _q(s: str) -> str:
    return s + '"'


def describe(it: Item, rng: random.Random) -> str:
    a = it.attrs
    c = it.category
    if c == "bearing":
        seal = _pick(rng, SEAL_WORDS[a["seal"]]) if a["seal"] != "open" else ""
        c3 = " C3" if a["c3"] else ""
        return _pick(
            rng,
            [
                f"Ball bearing {a['number']} {seal}{c3}".strip(),
                f"Bearing, deep groove {a['number']}{('-' + seal) if seal in ('2RS', '2RS1', 'ZZ', '2Z') else (' ' + seal if seal else '')}{c3} {a['bore']}x{a['od']}x{a['width']}mm",
                f"{a['number']} {seal} bearing{c3}".replace("  ", " "),
            ],
        )
    if c == "mounted bearing":
        return _pick(
            rng,
            [
                f"Pillow block bearing {a['frame']} frame, {_q(a['bore'])} bore, set screw, {a['housing'].lower()}",
                f"{a['bore']} pillow block, {a['frame']} series, {'stainless' if a['housing'] == 'STAINLESS' else 'cast iron'} housing",
            ],
        )
    if c == "tapered bearing":
        return f"Tapered roller bearing {a['kind']} {a['part']}"
    if c == "ball valve":
        mat = {"BR": "brass", "SS": "316 stainless", "CS": "carbon steel"}[a["material"]]
        ends = "threaded" if a["ends"] == "T" else "socket weld"
        return _pick(
            rng,
            [
                f"{_q(a['size'])} ball valve {a['pieces']}-piece {mat} {ends} full port",
                f"Ball valve {a['size']} {mat}, {a['pieces']}pc, {ends}",
            ],
        )
    if c in ("hex cap screw", "socket head cap screw", "set screw"):
        return _screw(it, rng)
    if c in ("hex nut", "lock nut", "flat washer", "lock washer"):
        return _nut(it, rng)
    if c == "o-ring":
        return _pick(
            rng,
            [
                f"O-ring {a['dash']} {_pick(rng, MAT_WORDS[a['material']])}",
                f"O-ring, AS568-{a['dash']}, {_pick(rng, MAT_WORDS[a['material']])}",
                f"-{a['dash']} o-rings {_pick(rng, MAT_WORDS[a['material']])}",
            ],
        )
    if c == "hydraulic fitting":
        return _hyd(it, rng)
    if c == "hydraulic hose":
        return _pick(
            rng,
            [
                f"Hydraulic hose {a['series']} -{int(a['dash'])}",
                f"{a['series']} hose -{a['dash']} ({a['psi']} psi)",
            ],
        )
    if c == "hose fitting":
        end = {
            "FJX": "female JIC swivel",
            "MP": "male pipe",
            "FJX90": "female JIC swivel 90",
            "MORB": "male ORB",
        }[a["end"]]
        return f"Crimp fitting for {a['series']} -{int(a['dash'])} hose x -{int(a['thread'])} {end}"
    if c == "pipe fitting":
        mat = {"BR": "brass", "BI": "black iron", "GV": "galvanized", "S316": "316 SS"}[a["material"]]
        shape = {
            "E90": "90 elbow",
            "E45": "45 elbow",
            "TEE": "tee",
            "CPL": "coupling",
            "NC": "close nipple",
            "N3": "nipple x 3 in",
            "PLG": "hex head plug",
            "CAP": "cap",
            "UN": "union",
        }[a["shape"]]
        return _pick(rng, [f"{_q(a['size'])} NPT {mat} {shape}", f"{mat.title()} {shape} {a['size']} NPT"])
    if c == "push-to-connect fitting":
        shape = {
            "MC": "male connector",
            "ME": "male elbow",
            "MBT": "male branch tee",
            "U": "straight union",
            "UE": "union elbow",
            "UT": "union tee",
        }[a["shape"]]
        tube = a["tube"].lower() if "MM" in a["tube"] else _q(a["tube"])
        thread = f" x {a['thread']} NPT" if a["thread"] else ""
        return _pick(
            rng,
            [f"Push-to-connect {shape} {tube} tube{thread}", f"Push in fitting, {shape}, {tube} OD{thread}"],
        )
    if c == "tubing":
        color = {"BLU": "blue", "BLK": "black", "CLR": "clear"}[a["color"]]
        return f"Polyurethane tubing {a['tube'].lower() if 'MM' in a['tube'] else _q(a['tube'])} OD {color}"
    if c == "v-belt":
        return _pick(
            rng,
            [
                f"V-belt {a['section']}{a['length']}",
                f"{a['section']}-{a['length']} v belt",
                f"Belt {a['section']}{a['length']}",
            ],
        )
    if c == "roller chain":
        k = {"10FT": "roller chain 10 ft", "CL": "connecting link", "OL": "offset link"}[a["kind"]]
        return f"#{a['size']} {k}"
    if c == "fuse":
        return _pick(
            rng,
            [
                f"Fuse class {a['class']} {a['amps']}A {a['volts']}V time delay",
                f"{a['amps']} amp class {a['class']} fuse, {a['volts']}V, time delay",
            ],
        )
    if c == "contactor":
        return f"IEC contactor {a['amps']}A 3 pole, {a['coil']} coil"
    if c == "terminal":
        if a["kind"] == "ring":
            return f"Ring terminal {a['awg']} AWG, {a['stud']} stud, vinyl"
        return {
            "BUT": f"Butt splice {a['awg']} AWG vinyl",
            "HSB": f"Heat shrink butt splice {a['awg']} AWG",
            "SPD": f"Spade terminal {a['awg']} AWG #10",
        }[a["kind"]]
    if c == "wire":
        color = {"BLK": "black", "WHT": "white", "RED": "red", "GRN": "green", "BLU": "blue"}[a["color"]]
        roll = " 500 ft roll" if it.uom == "RL" else ""
        return _pick(rng, [f"THHN {a['awg']} AWG stranded {color}{roll}", f"#{a['awg']} THHN {color}{roll}"])
    if c == "cable tie":
        color = "natural" if a["color"] == "NAT" else "UV black"
        return f"Cable ties {_q(a['length'])} {a['lbs']} lb {color}"
    if c == "cutoff wheel":
        return _pick(
            rng,
            [
                f"Cut off wheel {a['dia']} x {a['thick']} x {a['arbor']} type {a['type']}",
                f"{a['dia']} cutoff wheel {a['thick']} T{a['type']}",
            ],
        )
    if c == "flap disc":
        grain = {"Z": "zirconia", "C": "ceramic", "A": "aluminum oxide"}[a["grain"]]
        return f"Flap disc {a['dia']} {a['grit']} grit {grain} type {a['type']}"
    if c == "drill bit":
        fin = {"BO": "HSS black oxide", "CO": "cobalt", "TN": "TiN coated"}[a["finish"]]
        return _pick(rng, [f"{_q(a['size'])} jobber drill {fin}", f"Drill bit {a['size']} {fin} 135 split point"])
    if c == "glove":
        if a["kind"] == "nitrile":
            return f"Nitrile gloves {a['mil']} mil, size {a['size']}, box of 100"
        return f"Cut resistant gloves {a['level']} size {a['size']}"
    if c == "safety glasses":
        lens = {"CLR": "clear", "SMK": "smoke", "AMB": "amber", "IO": "indoor/outdoor"}[a["lens"]]
        return f"Safety glasses {lens} lens{' anti-fog' if a['af'] else ''}"
    if c == "threaded rod":
        return f"Threaded rod {a['dia']}-{a['tpi']} x {a['feet']} ft {_pick(rng, INCH_FINISH[a['finish']])}"
    if c == "anchor":
        return f"Wedge anchor {a['dia']} x {a['length']} {_pick(rng, INCH_FINISH[a['finish']])}"
    if c == "hose clamp":
        return f"Hose clamp #{a['size']} {'all stainless' if a['material'] == 'SS' else 'worm gear, zinc plated screw'}"
    if c == "grease fitting":
        ang = {"STR": "straight", "45": "45 deg", "90": "90 deg"}[a["angle"]]
        return f"Grease fitting {a['thread']} {ang}"
    if c == "shaft collar":
        return f"Shaft collar {_q(a['bore'])} bore set screw {'stainless' if a['finish'] == 'SS' else 'black oxide'}"
    if c == "retaining ring":
        return f"External retaining ring {a['shaft']} shaft{' stainless' if a['finish'] == 'SS' else ' spring steel'}"
    return it.description.lower()


def _screw(it: Item, rng: random.Random) -> str:
    a = it.attrs
    c = it.category
    fin = _pick(rng, INCH_FINISH[a["finish"]])
    if a.get("system") == "metric":
        size = _pick(
            rng,
            [
                f"{a['dia']}-{a['pitch']} x {a['length']}",
                f"{a['dia']}x{a['length']}",
                f"{a['dia']} x {a['length']}mm",
            ],
        )
        kind = "hex cap screw" if c == "hex cap screw" else "socket head cap screw"
        grade = (
            ""
            if c != "hex cap screw"
            else {"8.8": " class 8.8", "10.9": " class 10.9", "A2": " A2 stainless"}[a["grade"]]
        )
        return f"{kind.capitalize()} {size}{grade} {fin if a['finish'] != 'SS' or not grade else ''}".strip()
    coarse = COARSE_TPI.get(a["dia"]) == a["tpi"]
    keep_pitch = rng.random() < 0.75
    thread = f"{a['dia']}-{a['tpi']}" if not coarse or keep_pitch else a["dia"]  # only a coarse thread goes unstated
    length = _len(a["length"], rng)
    if c == "hex cap screw":
        grade = {
            "2": "grade 2",
            "5": _pick(rng, ["grade 5", "gr 5", "gr5"]),
            "8": _pick(rng, ["grade 8", "gr 8", "gr8"]),
            "SS": "",
        }[a["grade"]]
        kind = _pick(rng, ["hex cap screw", "hex head cap screw", "HHCS", "hex bolt"])
        return f"{thread} x {length} {kind} {grade} {fin}".replace("  ", " ").strip()
    if c == "socket head cap screw":
        return f"Socket head cap screw {thread} x {length} {fin}"
    return f"Set screw cup point {thread} x {length} {fin}"


def _nut(it: Item, rng: random.Random) -> str:
    a = it.attrs
    c = it.category
    fin = _pick(rng, INCH_FINISH.get(a["finish"], ["zinc"]))
    if a.get("system") == "metric":
        return {
            "hex nut": f"Hex nut {a['dia']}-{a['tpi']} class 8 zinc",
            "lock nut": f"Nylon insert lock nut {a['dia']}-{a['tpi']}",
            "flat washer": f"Flat washer {a['dia']} DIN 125 zinc",
            "lock washer": f"Split lock washer {a['dia']} zinc",
        }[c]
    if c == "hex nut":
        gr = " grade 8" if a["finish"] == "YZ" else ""
        return f"Hex nut {a['dia']}-{a['tpi']}{gr} {fin}"
    if c == "lock nut":
        return _pick(rng, [f"Nylock nut {a['dia']}-{a['tpi']} {fin}", f"Lock nut nylon insert {a['dia']}-{a['tpi']}"])
    if c == "flat washer":
        return f"{a['dia']} SAE flat washer {fin}"
    return f"{a['dia']} split lock washer {fin}"


def _hyd(it: Item, rng: random.Random) -> str:
    a = it.attrs
    words = {
        "6400": "straight adapter JIC x ORB",
        "6801": "90 elbow JIC x ORB",
        "6802": "45 elbow JIC x ORB",
        "6500": "adapter male JIC x female JIC swivel",
        "2403": "adapter JIC x NPT",
        "2501": "90 elbow JIC x NPT",
        "2404": "JIC union",
        "2603": "JIC tee",
        "0306": "JIC cap",
    }[a["shape"]]
    size = (
        f"-{int(a['a'])} x -{int(a['b'])}"
        if a["a"] != a["b"] or a["shape"] in ("6400", "6801", "6802", "6500", "2403", "2501")
        else f"-{int(a['a'])}"
    )
    mat = " stainless" if a["material"] == "SS" else ""
    return _pick(rng, [f"Hydraulic {words} {size}{mat}", f"{size.strip()} {words}{mat}"])


# --- part numbers ---------------------------------------------------------------------------

MAKER_PREFIX = re.compile(r"^(TB|AB-|TP-|HF-|HC-|HH-|DS-|KA-|RG-|PP-|AS-|BD-|PF-|HV-)")


def part_number(it: Item, style: str, rng: random.Random) -> str | None:
    pn = it.mfr_pn
    if style == "exact":
        return pn
    if style == "loose":
        return _pick(rng, [pn.replace("-", ""), pn.replace("-", " "), pn.lower(), pn.replace("-", ".")])
    if style == "noprefix":
        stem = MAKER_PREFIX.sub("", pn)
        if it.category == "o-ring":
            return f"2-{it.attrs['dash']}-{it.attrs['material']}"
        return stem
    if style == "nozero":
        stem = MAKER_PREFIX.sub("", pn)
        return re.sub(r"(?<![0-9])0+(?=[0-9])", "", stem)
    if style == "alt":
        return it.alt_pns[0] if it.alt_pns else pn
    if style == "sku":
        return it.sku
    if style == "generic":  # bearings: the interchange designation, no maker
        a = it.attrs
        seal = {
            "open": "",
            "ZZ": _pick(rng, ["ZZ", "-ZZ", "-2Z"]),
            "2RS": _pick(rng, ["2RS", "-2RS", "-2RS1", " 2RS"]),
        }[a["seal"]]
        c3 = _pick(rng, ["/C3", " C3", "C3"]) if a["c3"] else ""
        return f"{a['number']}{seal}{c3}"
    return None


def pn_styles(it: Item) -> list[tuple[str, float]]:
    """Which part-number styles make sense for this kind of item, with weights."""
    c = it.category
    if c == "bearing":
        return [("generic", 6), ("exact", 2), ("loose", 1), (None, 1)]  # type: ignore[list-item]
    if c in ("tapered bearing",):
        return [("noprefix", 6), ("exact", 2)]
    if c in (
        "hex cap screw",
        "socket head cap screw",
        "set screw",
        "hex nut",
        "lock nut",
        "flat washer",
        "lock washer",
        "threaded rod",
        "anchor",
    ):
        return [(None, 8), ("exact", 1), ("sku", 1)]  # type: ignore[list-item]
    if c == "o-ring":
        return [("noprefix", 3), ("alt", 2), ("exact", 1), (None, 3)]  # type: ignore[list-item]
    if c == "hydraulic fitting":
        return [("noprefix", 4), ("nozero", 2), ("exact", 2), ("loose", 1), (None, 1)]  # type: ignore[list-item]
    if c == "v-belt":
        return [("exact", 4), ("alt", 2), (None, 2)]  # type: ignore[list-item]
    if c in ("wire", "cable tie", "glove", "safety glasses", "drill bit"):
        return [(None, 5), ("exact", 2), ("sku", 1)]  # type: ignore[list-item]
    return [("exact", 3), ("loose", 2), ("noprefix", 1), ("sku", 1), (None, 3)]  # type: ignore[list-item]


def choose_style(it: Item, rng: random.Random) -> str | None:
    styles = pn_styles(it)
    total = sum(w for _, w in styles)
    r = rng.random() * total
    for s, w in styles:
        r -= w
        if r <= 0:
            return s
    return styles[-1][0]


def names_one_maker(it: Item, style: str | None) -> bool:
    """For the label: does the part number as written point at one maker? A maker whose numbers carry
    no prefix (Ostrava's 6202-2Z) writes the generic designation, so any maker's version is right."""
    if (
        it.category in ("bearing", "tapered bearing")
        and MAKER_PREFIX.match(it.mfr_pn) is None
        and not re.match(r"^[A-Z]{2,}", it.mfr_pn)
    ):
        return style == "sku"
    return brand_specific(it, style)


def brand_specific(it: Item, style: str | None) -> bool:
    """A part number in the maker's own form names that maker: only that item is a correct match."""
    generic_stem = it.category in (
        "o-ring",
        "tapered bearing",
        "mounted bearing",
        "bearing",
        "push-to-connect fitting",
        "tubing",
    )
    return style in ("exact", "loose", "sku") or (style in ("noprefix", "nozero") and not generic_stem)


# --- quantities -----------------------------------------------------------------------------


def quantity(it: Item, rng: random.Random) -> tuple[int, str]:
    """(qty, uom) as the customer asks: fasteners often in pieces, wire in feet, belts each."""
    if it.uom in ("BX", "PK") and it.pack_qty > 1:
        if rng.random() < 0.55:
            return rng.choice([1, 2, 3, 4, 5, 10]), it.uom
        return it.pack_qty * rng.choice([1, 2, 3, 5]) // rng.choice([1, 1, 2]), "EA"
    if it.uom == "FT":
        return rng.choice([25, 50, 100, 200, 250, 500]), "FT"
    if it.uom == "RL":
        return rng.choice([1, 2, 4]), "RL"
    if it.uom == "PR":
        return rng.choice([6, 12, 24, 36]), "PR"
    return rng.choice([1, 2, 2, 4, 5, 6, 8, 10, 12, 20, 25, 50]), "EA"
