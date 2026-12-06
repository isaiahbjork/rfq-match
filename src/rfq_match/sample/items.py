"""The sample item universe: everything Harbor Line Supply (an invented distributor) could sell.

`universe()` builds about 6,800 items from part-number conventions used across MRO distribution
(bearing designations, inch and metric fastener sizes, AS568 o-rings, SAE fitting numbers, V-belts,
fuses, abrasives). The catalog stocks 5,000 of them; the rest are "not stocked", which is where the
RFQ generator gets its near-miss lines (a size, grade or brand the distributor doesn't carry).

Every maker name is invented. Each item keeps its attributes so the RFQ generator can write the
description the way a customer would, not the way the catalog does.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from fractions import Fraction


@dataclass
class Item:
    category: str
    mfr: str
    mfr_pn: str
    description: str  # catalog style: "SCR HEX CAP 3/8-16 X 1-1/2 GR8 YEL ZN"
    uom: str  # EA, BX, PK, FT, RL, PR
    pack_qty: int
    attrs: dict[str, str] = field(default_factory=dict)
    alt_pns: list[str] = field(default_factory=list)
    sku: str = ""


def frac(x: Fraction) -> str:
    """1.5 -> '1-1/2', 0.375 -> '3/8', 2 -> '2'."""
    whole, rest = divmod(x, 1)
    if rest == 0:
        return str(int(whole))
    part = f"{rest.numerator}/{rest.denominator}"
    return f"{int(whole)}-{part}" if whole else part


def F(s: str) -> Fraction:
    if "-" in s:
        a, b = s.split("-")
        return Fraction(a) + Fraction(b)
    return Fraction(s)


# --- bearings -------------------------------------------------------------------------------

BEARING_DIMS = {  # series -> list of (number, bore, od, width) in mm
    "60": [
        (f"60{i:02d}", b, o, w)
        for i, (b, o, w) in enumerate(
            [
                (10, 26, 8),
                (12, 28, 8),
                (15, 32, 9),
                (17, 35, 10),
                (20, 42, 12),
                (25, 47, 12),
                (30, 55, 13),
                (35, 62, 14),
                (40, 68, 15),
                (45, 75, 16),
                (50, 80, 16),
                (55, 90, 18),
                (60, 95, 18),
            ]
        )
    ],
    "62": [
        (f"62{i:02d}", b, o, w)
        for i, (b, o, w) in enumerate(
            [
                (10, 30, 9),
                (12, 32, 10),
                (15, 35, 11),
                (17, 40, 12),
                (20, 47, 14),
                (25, 52, 15),
                (30, 62, 16),
                (35, 72, 17),
                (40, 80, 18),
                (45, 85, 19),
                (50, 90, 20),
                (55, 100, 21),
                (60, 110, 22),
                (65, 120, 23),
                (70, 125, 24),
                (75, 130, 25),
                (80, 140, 26),
            ]
        )
    ],
    "63": [
        (f"63{i:02d}", b, o, w)
        for i, (b, o, w) in enumerate(
            [
                (10, 35, 11),
                (12, 37, 12),
                (15, 42, 13),
                (17, 47, 14),
                (20, 52, 15),
                (25, 62, 17),
                (30, 72, 19),
                (35, 80, 21),
                (40, 90, 23),
                (45, 100, 25),
                (50, 110, 27),
                (55, 120, 29),
                (60, 130, 31),
            ]
        )
    ],
    "68": [
        (f"68{i:02d}", b, o, w)
        for i, (b, o, w) in enumerate(
            [
                (10, 19, 5),
                (12, 21, 5),
                (15, 24, 5),
                (17, 26, 5),
                (20, 32, 7),
                (25, 37, 7),
                (30, 42, 7),
                (35, 47, 7),
                (40, 52, 7),
                (45, 58, 7),
                (50, 65, 7),
            ]
        )
    ],
    "69": [
        (f"69{i:02d}", b, o, w)
        for i, (b, o, w) in enumerate(
            [
                (10, 22, 6),
                (12, 24, 6),
                (15, 28, 7),
                (17, 30, 7),
                (20, 37, 9),
                (25, 42, 9),
                (30, 47, 9),
                (35, 55, 10),
                (40, 62, 12),
                (45, 68, 12),
                (50, 72, 12),
            ]
        )
    ],
}

# seal: (code, catalog words, how each maker writes it)
SEALS = [
    ("open", "OPEN", {"Ostrava": "", "Tamsen": "", "Ardent": ""}),
    ("ZZ", "2 SHIELDS", {"Ostrava": "-2Z", "Tamsen": "-ZZ", "Ardent": "ZZ"}),
    ("2RS", "2 SEALS", {"Ostrava": "-2RS1", "Tamsen": "-2RS", "Ardent": "2RS"}),
]


def bearings() -> list[Item]:
    out: list[Item] = []
    for maker, prefix in (("Ostrava", ""), ("Tamsen", "TB"), ("Ardent", "AB-")):
        for series in BEARING_DIMS.values():
            for number, bore, od, width in series:
                for seal, words, codes in SEALS:
                    for c3 in (False, True):
                        if c3 and seal == "open":
                            continue
                        suffix = codes[maker] + (
                            ("/C3" if maker == "Ostrava" else "-C3" if maker == "Tamsen" else "C3") if c3 else ""
                        )
                        pn = f"{prefix}{number}{suffix}"
                        seal_word = "" if seal == "open" else f" {seal}"
                        desc = (
                            f"BRG BALL DEEP GRV {number}{seal_word}{' C3' if c3 else ''} {bore}X{od}X{width}MM {words}"
                        )
                        name = {"Ostrava": "Ostrava Bearing Works", "Tamsen": "Tamsen", "Ardent": "Ardent"}[maker]
                        out.append(
                            Item(
                                "bearing",
                                name,
                                pn,
                                desc,
                                "EA",
                                1,
                                {
                                    "number": number,
                                    "seal": seal,
                                    "c3": "C3" if c3 else "",
                                    "bore": str(bore),
                                    "od": str(od),
                                    "width": str(width),
                                },
                            )
                        )
    # mounted units: set-screw pillow blocks, inch bores
    for maker, pfx in (("Ostrava Bearing Works", "UCP"), ("Tamsen", "TP-")):
        for frame, bores in (
            ("204", ["12"]),
            ("205", ["14", "16"]),
            ("206", ["18", "20"]),
            ("207", ["20", "22", "23"]),
            ("208", ["24", "25"]),
            ("209", ["26", "28"]),
            ("210", ["30", "31"]),
            ("211", ["32", "35"]),
            ("212", ["36", "39"]),
        ):
            for sixteenths in bores:
                inch = frac(Fraction(int(sixteenths), 16))
                for housing, hw in (("", "CAST IRON"), ("-SS", "STAINLESS")):
                    out.append(
                        Item(
                            "mounted bearing",
                            maker,
                            f"{pfx}{frame}-{sixteenths}{housing}",
                            f"BRG PILLOW BLOCK {frame} {inch} BORE SET SCREW {hw}",
                            "EA",
                            1,
                            {"frame": frame, "bore": inch, "housing": hw},
                        )
                    )
    # tapered roller cones and cups (inch series)
    for cone, cup, cone_bore in (
        ("LM11949", "LM11910", "3/4"),
        ("L44643", "L44610", "1"),
        ("L44649", "L44610", "1-1/16"),
        ("LM67048", "LM67010", "1-1/4"),
        ("LM48548", "LM48510", "1-3/8"),
        ("LM501349", "LM501310", "1-5/8"),
        ("15578", "15520", "1"),
        ("25580", "25520", "1-3/4"),
        ("M86649", "M86610", "1"),
        ("HM88649", "HM88610", "1-3/8"),
        ("LM12749", "LM12710", "7/8"),
        ("LM29749", "LM29710", "1-1/2"),
    ):
        for maker, pfx in (("Ostrava Bearing Works", ""), ("Tamsen", "T")):
            out.append(
                Item(
                    "tapered bearing",
                    maker,
                    f"{pfx}{cone}",
                    f"BRG TAPERED ROLLER CONE {cone} {cone_bore} BORE",
                    "EA",
                    1,
                    {"part": cone, "kind": "cone", "bore": cone_bore},
                )
            )
            out.append(
                Item(
                    "tapered bearing",
                    maker,
                    f"{pfx}{cup}",
                    f"BRG TAPERED ROLLER CUP {cup}",
                    "EA",
                    1,
                    {"part": cup, "kind": "cup", "bore": cone_bore},
                )
            )
    return out


def valves() -> list[Item]:
    out = []
    for size in ("1/4", "3/8", "1/2", "3/4", "1", "1-1/4", "1-1/2", "2"):
        code = f"{int(F(size) * 16):02d}"
        for mat, words in (("BR", "BRASS FULL PORT"), ("SS", "SS316 FULL PORT"), ("CS", "CARBON STL")):
            for ends, ew in (("T", "FNPT"), ("SW", "SOCKET WELD")):
                if mat == "BR" and ends == "SW":
                    continue
                for pieces in ("2", "3"):
                    if mat == "BR" and pieces == "3":
                        continue
                    out.append(
                        Item(
                            "ball valve",
                            "Halvorsen Valve",
                            f"HV-{pieces}{mat}-{code}{ends}",
                            f"VALVE BALL {pieces}PC {words} {size} {ew} 1000WOG",
                            "EA",
                            1,
                            {"size": size, "material": mat, "ends": ends, "pieces": pieces},
                        )
                    )
    return out


# --- fasteners ------------------------------------------------------------------------------

INCH_THREADS = [
    ("1/4", 20),
    ("5/16", 18),
    ("3/8", 16),
    ("7/16", 14),
    ("1/2", 13),
    ("5/8", 11),
    ("3/4", 10),
    ("1/4", 28),
    ("3/8", 24),
    ("1/2", 20),
]
INCH_LENGTHS = [
    "1/2",
    "5/8",
    "3/4",
    "7/8",
    "1",
    "1-1/4",
    "1-1/2",
    "1-3/4",
    "2",
    "2-1/4",
    "2-1/2",
    "2-3/4",
    "3",
    "3-1/2",
    "4",
    "4-1/2",
    "5",
    "5-1/2",
    "6",
]
METRIC_THREADS = [("M5", "0.8"), ("M6", "1.0"), ("M8", "1.25"), ("M10", "1.5"), ("M12", "1.75"), ("M16", "2.0")]
METRIC_LENGTHS = [10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 100]
FINISH_WORDS = {"ZP": "ZN", "YZ": "YEL ZN", "PL": "PLAIN", "SS": "18-8 SS", "BO": "BLK OX"}


def _dia_code(dia: str) -> str:
    return f"{int(F(dia) * 16):02d}"  # sixteenths: 3/8 -> 06


def _len_code(length: str) -> str:
    return f"{int(F(length) * 100):04d}"  # hundredths: 1-1/2 -> 0150


def fasteners() -> list[Item]:
    out: list[Item] = []
    for dia, tpi in INCH_THREADS:
        d = F(dia)
        for length in INCH_LENGTHS:
            ln = F(length)
            if ln < d * 2 or (d <= Fraction(5, 16) and ln > 4):
                continue
            for grade, finish in (("2", "ZP"), ("5", "ZP"), ("5", "PL"), ("8", "YZ"), ("8", "PL"), ("SS", "SS")):
                pack = 100 if ln <= 2 and d <= Fraction(1, 2) else 50 if ln <= 4 else 25
                g = "GR" + grade if grade != "SS" else ""
                pn = f"C{grade if grade != 'SS' else 'S'}-{_dia_code(dia)}{tpi}-{_len_code(length)}-{finish}"
                desc = f"SCR HEX CAP {dia}-{tpi} X {length} {g + ' ' if g else ''}{FINISH_WORDS[finish]} BX/{pack}"
                out.append(
                    Item(
                        "hex cap screw",
                        "Kessler Fasteners",
                        pn,
                        desc,
                        "BX",
                        pack,
                        {
                            "system": "inch",
                            "dia": dia,
                            "tpi": str(tpi),
                            "length": length,
                            "grade": grade,
                            "finish": finish,
                        },
                    )
                )
    for dia, pitch in METRIC_THREADS:
        for mm in METRIC_LENGTHS:
            if mm < int(dia[1:]) * 2 or mm > int(dia[1:]) * 8:
                continue
            for cls, finish in (("8.8", "ZP"), ("10.9", "PL"), ("A2", "SS")):
                pack = 100 if mm <= 40 else 50
                pn = f"CM{cls.replace('.', '')}-{dia}-{pitch}X{mm}-{finish}"
                desc = f"SCR HEX CAP {dia}-{pitch} X {mm}MM {'CL' + cls if cls != 'A2' else 'A2-70'} {FINISH_WORDS[finish]} BX/{pack}"
                out.append(
                    Item(
                        "hex cap screw",
                        "Kessler Fasteners",
                        pn,
                        desc,
                        "BX",
                        pack,
                        {
                            "system": "metric",
                            "dia": dia,
                            "pitch": pitch,
                            "length": str(mm),
                            "grade": cls,
                            "finish": finish,
                        },
                    )
                )
    # socket head cap screws
    for dia, tpi in INCH_THREADS[:5]:
        for length in INCH_LENGTHS[:12]:
            if F(length) < F(dia) * 2:
                continue
            for finish in ("BO", "SS"):
                pack = 50
                pn = f"CSH{'A' if finish == 'BO' else 'S'}-{_dia_code(dia)}{tpi}-{_len_code(length)}"
                desc = f"SCR SOC HD CAP {dia}-{tpi} X {length} {'ALLOY ' if finish == 'BO' else ''}{FINISH_WORDS[finish]} BX/{pack}"
                out.append(
                    Item(
                        "socket head cap screw",
                        "Kessler Fasteners",
                        pn,
                        desc,
                        "BX",
                        pack,
                        {"system": "inch", "dia": dia, "tpi": str(tpi), "length": length, "finish": finish},
                    )
                )
    # nuts and washers
    for dia, tpi in INCH_THREADS:
        for kind, code, words, finish in (
            ("hex nut", "NH5", "NUT HEX FIN", "ZP"),
            ("hex nut", "NH8", "NUT HEX FIN GR8", "YZ"),
            ("lock nut", "NL", "NUT LOCK NYLON INS", "ZP"),
            ("flat washer", "WF", "WASHER FLAT SAE", "ZP"),
            ("lock washer", "WL", "WASHER LOCK SPLIT", "ZP"),
        ):
            if kind.endswith("washer") and tpi in (28, 24, 20):
                continue
            thread = "" if kind.endswith("washer") else f"-{tpi}"
            pn = f"{code}-{_dia_code(dia)}{tpi if thread else ''}-{finish}"
            pack = 100
            desc = f"{words} {dia}{thread} {FINISH_WORDS[finish]} BX/{pack}"
            out.append(
                Item(
                    kind,
                    "Kessler Fasteners",
                    pn,
                    desc,
                    "BX",
                    pack,
                    {"system": "inch", "dia": dia, "tpi": str(tpi) if thread else "", "finish": finish},
                )
            )
    return out


# --- o-rings --------------------------------------------------------------------------------


def _as568_sizes() -> list[tuple[str, str]]:
    sizes: list[tuple[str, str]] = []
    sizes += [(f"{n:03d}", ".070") for n in range(4, 51)]
    sizes += [(f"{n:03d}", ".103") for n in range(102, 179)]
    sizes += [(f"{n:03d}", ".139") for n in range(201, 285)]
    sizes += [(f"{n:03d}", ".210") for n in range(309, 396)]
    sizes += [(f"{n:03d}", ".275") for n in range(425, 476)]
    return sizes


ORING_MATERIALS = [
    ("N70", "NBR 70", "buna-n 70"),
    ("V75", "FKM 75", "viton 75"),
    ("E70", "EPDM 70", "epdm 70"),
    ("S70", "SILICONE 70", "silicone 70"),
]


def orings() -> list[Item]:
    out = []
    for dash, cs in _as568_sizes():
        for code, words, _ in ORING_MATERIALS:
            pack = 100 if int(dash) < 300 else 25
            out.append(
                Item(
                    "o-ring",
                    "Delmar Seal",
                    f"DS-2{dash}-{code}",
                    f"ORING AS568-{dash} {words} {cs} CS PK/{pack}",
                    "PK",
                    pack,
                    {"dash": dash, "material": code, "cs": cs},
                    alt_pns=[f"AS568-{dash}-{code}"],
                )
            )
    return out


# --- fluid power ----------------------------------------------------------------------------

DASH_INCH = {"02": "1/8", "04": "1/4", "06": "3/8", "08": "1/2", "10": "5/8", "12": "3/4", "16": "1"}
HYD_SHAPES = [  # code, words, ends, customer words
    ("6400", "ADPT STR MJIC X MORB", 2, "straight adapter male JIC x male ORB"),
    ("6801", "ELB 90 MJIC X MORB", 2, "90 elbow male JIC x male ORB"),
    ("6802", "ELB 45 MJIC X MORB", 2, "45 elbow male JIC x male ORB"),
    ("6500", "ADPT STR MJIC X FJIC SWVL", 2, "adapter male JIC x female JIC swivel"),
    ("2403", "ADPT STR MJIC X MNPT", 2, "straight adapter male JIC x male pipe"),
    ("2501", "ELB 90 MJIC X MNPT", 2, "90 elbow male JIC x male pipe"),
    ("2404", "UNION STR MJIC X MJIC", 1, "JIC union"),
    ("2603", "TEE UNION MJIC", 1, "JIC tee"),
    ("0306", "CAP FJIC", 1, "JIC cap"),
]
HYD_PAIRS = [
    ("04", "04"),
    ("04", "06"),
    ("06", "04"),
    ("06", "06"),
    ("06", "08"),
    ("08", "06"),
    ("08", "08"),
    ("08", "10"),
    ("10", "08"),
    ("10", "10"),
    ("12", "12"),
    ("12", "16"),
    ("16", "16"),
]


def fluid_power() -> list[Item]:
    out = []
    for code, words, ends, _ in HYD_SHAPES:
        pairs = HYD_PAIRS if ends == 2 else [(d, d) for d in ("04", "06", "08", "10", "12", "16")]
        for a, b in pairs:
            for mat in ("STL", "SS"):
                pn = f"HF-{code}-{a}-{b}" if ends == 2 else f"HF-{code}-{a}"
                if mat == "SS":
                    pn += "-SS"
                size = f"{DASH_INCH[a]} X {DASH_INCH[b]}" if ends == 2 else DASH_INCH[a]
                out.append(
                    Item(
                        "hydraulic fitting",
                        "Pinecrest Hydraulics",
                        pn,
                        f"FTG HYD {words} {size} {mat}",
                        "EA",
                        1,
                        {"shape": code, "a": a, "b": b, "material": mat},
                    )
                )
    for series, psi in (("100R1AT", "2250"), ("100R2AT", "4000"), ("100R17", "3000")):
        for dash in ("04", "06", "08", "10", "12", "16"):
            pn = f"HH-{series.replace('100', '')}-{dash}"
            out.append(
                Item(
                    "hydraulic hose",
                    "Pinecrest Hydraulics",
                    pn,
                    f"HOSE HYD {series} -{dash} {DASH_INCH[dash]} ID {psi}PSI",
                    "FT",
                    1,
                    {"series": series, "dash": dash, "psi": psi},
                )
            )
            for end, words in (("FJX", "FJIC SWVL"), ("MP", "MNPT"), ("FJX90", "FJIC SWVL 90"), ("MORB", "MORB")):
                for thread in [dash, f"{int(dash) + 2:02d}"] if end != "MORB" else [dash]:
                    if thread not in DASH_INCH:
                        continue
                    pn2 = f"HC-{series[3:5]}{end}-{dash}{thread}"
                    out.append(
                        Item(
                            "hose fitting",
                            "Pinecrest Hydraulics",
                            pn2,
                            f"FTG HOSE CRIMP {series} -{dash} X {words} -{thread}",
                            "EA",
                            1,
                            {"series": series, "dash": dash, "end": end, "thread": thread},
                        )
                    )
    # pipe fittings
    pipe = ["1/8", "1/4", "3/8", "1/2", "3/4", "1", "1-1/4", "1-1/2", "2", "2-1/2", "3"]
    for size in pipe:
        for mat, mat_words in (("BR", "BRASS"), ("BI", "BLK IRON 150#"), ("GV", "GALV 150#"), ("S316", "SS316 150#")):
            for shape, words in (
                ("E90", "ELBOW 90 FNPT"),
                ("E45", "ELBOW 45 FNPT"),
                ("TEE", "TEE FNPT"),
                ("CPL", "COUPLING FNPT"),
                ("NC", "NIPPLE CLOSE"),
                ("N3", "NIPPLE 3 IN"),
                ("PLG", "PLUG HEX HD"),
                ("CAP", "CAP FNPT"),
                ("UN", "UNION FNPT"),
            ):
                pn = f"PF-{mat}-{shape}-{_dia_code(size) if F(size) < 1 else int(F(size) * 16)}"
                out.append(
                    Item(
                        "pipe fitting",
                        "Pinecrest Hydraulics",
                        pn,
                        f"FTG PIPE {mat_words} {words} {size}",
                        "EA",
                        1,
                        {"size": size, "material": mat, "shape": shape},
                    )
                )
    # push-to-connect
    tubes = ["5/32", "1/4", "5/16", "3/8", "1/2", "4MM", "6MM", "8MM", "10MM", "12MM"]
    for maker, pfx in (("Pellam Pneumatic", "PP"), ("Airsure", "AS")):
        for tube in tubes:
            tcode = tube.replace("MM", "M") if "MM" in tube else _dia_code(tube)
            for shape, words in (("MC", "MALE CONN"), ("ME", "MALE ELBOW"), ("MBT", "MALE BRANCH TEE")):
                for thread in ("1/8", "1/4", "3/8"):
                    if "MM" not in tube and F(tube) >= Fraction(1, 2) and thread == "1/8":
                        continue
                    pn = f"{pfx}-{shape}{tcode}-{_dia_code(thread)}"
                    out.append(
                        Item(
                            "push-to-connect fitting",
                            maker,
                            pn,
                            f"FTG PNEU PTC {words} {tube} TUBE X {thread} NPT",
                            "EA",
                            1,
                            {"tube": tube, "thread": thread, "shape": shape},
                        )
                    )
            for shape, words in (("U", "UNION STR"), ("UE", "UNION ELBOW"), ("UT", "UNION TEE")):
                out.append(
                    Item(
                        "push-to-connect fitting",
                        maker,
                        f"{pfx}-{shape}{tcode}",
                        f"FTG PNEU PTC {words} {tube} TUBE",
                        "EA",
                        1,
                        {"tube": tube, "thread": "", "shape": shape},
                    )
                )
        for tube in tubes:
            for color in ("BLU", "BLK", "CLR"):
                tcode = tube.replace("MM", "M") if "MM" in tube else _dia_code(tube)
                out.append(
                    Item(
                        "tubing",
                        maker,
                        f"{pfx}-PU{tcode}-{color}",
                        f"TUBING POLYURETHANE {tube} OD {color}",
                        "FT",
                        1,
                        {"tube": tube, "color": color},
                    )
                )
    return out


# --- power transmission ---------------------------------------------------------------------


def belts() -> list[Item]:
    out = []
    for length in range(20, 129, 2):
        out.append(
            Item(
                "v-belt",
                "Brannock Drive",
                f"A{length}",
                f"BELT V CLASSICAL A{length} 1/2 X {length + 2} OC",
                "EA",
                1,
                {"section": "A", "length": str(length)},
                alt_pns=[f"4L{(length + 2) * 10}"],
            )
        )
    for length in range(30, 161, 2):
        out.append(
            Item(
                "v-belt",
                "Brannock Drive",
                f"B{length}",
                f"BELT V CLASSICAL B{length} 21/32 X {length + 3} OC",
                "EA",
                1,
                {"section": "B", "length": str(length)},
                alt_pns=[f"5L{(length + 3) * 10}"],
            )
        )
    for size in ("35", "40", "50", "60", "80"):
        for kind, words, uom in (
            ("10FT", "CHAIN ROLLER RIVETED 10FT BOX", "EA"),
            ("CL", "CONNECTING LINK", "EA"),
            ("OL", "OFFSET LINK", "EA"),
        ):
            out.append(
                Item(
                    "roller chain",
                    "Brannock Drive",
                    f"BD-{size}-{kind}",
                    f"{words} #{size}",
                    uom,
                    1,
                    {"size": size, "kind": kind},
                )
            )
    return out


# --- electrical -----------------------------------------------------------------------------


def electrical() -> list[Item]:
    out = []
    amps = [
        1,
        2,
        3,
        5,
        6,
        8,
        10,
        12,
        15,
        17,
        20,
        25,
        30,
        35,
        40,
        45,
        50,
        60,
        70,
        80,
        90,
        100,
        110,
        125,
        150,
        175,
        200,
        225,
        250,
        300,
        400,
    ]
    for cls, volts in (("RK5", "250"), ("RK5", "600"), ("J", "600"), ("CC", "600")):
        for a in amps:
            if cls == "CC" and a > 30:
                continue
            if cls == "J" and a > 200:
                continue
            pn = f"B{cls}-{a}" + ("-6" if cls == "RK5" and volts == "600" else "")
            out.append(
                Item(
                    "fuse",
                    "Marlow Electrical",
                    pn,
                    f"FUSE CLASS {cls} TIME DELAY {volts}V {a}A",
                    "EA",
                    1,
                    {"class": cls, "volts": volts, "amps": str(a)},
                )
            )
    for a in (9, 12, 18, 25, 32, 40, 50, 65):
        for coil in ("24VDC", "24VAC", "120VAC", "240VAC"):
            out.append(
                Item(
                    "contactor",
                    "Marlow Electrical",
                    f"BLC-{a}-{coil.replace('VAC', 'A').replace('VDC', 'D')}",
                    f"CONTACTOR IEC 3P {a}A COIL {coil}",
                    "EA",
                    1,
                    {"amps": str(a), "coil": coil},
                )
            )
    for awg, color in (("22-18", "RED"), ("16-14", "BLU"), ("12-10", "YEL")):
        for stud in ("#6", "#8", "#10", "1/4", "5/16", "3/8"):
            sc = stud.replace("#", "") if "#" in stud else _dia_code(stud) + "S"
            out.append(
                Item(
                    "terminal",
                    "Marlow Electrical",
                    f"BRT-{awg.replace('-', '')}-{sc}",
                    f"TERM RING VINYL {awg} AWG {stud} STUD {color} PK/100",
                    "PK",
                    100,
                    {"kind": "ring", "awg": awg, "stud": stud},
                )
            )
        for kind, words in (
            ("BUT", "BUTT SPLICE VINYL"),
            ("HSB", "BUTT SPLICE HEAT SHRINK"),
            ("SPD", "SPADE #10 VINYL"),
        ):
            out.append(
                Item(
                    "terminal",
                    "Marlow Electrical",
                    f"B{kind}-{awg.replace('-', '')}",
                    f"TERM {words} {awg} AWG {color} PK/100",
                    "PK",
                    100,
                    {"kind": kind, "awg": awg},
                )
            )
    for awg in ("14", "12", "10", "8", "6"):
        for color in ("BLK", "WHT", "RED", "GRN", "BLU"):
            out.append(
                Item(
                    "wire",
                    "Marlow Electrical",
                    f"THHN-{awg}-{color}",
                    f"WIRE THHN {awg} AWG STR {color} PER FT",
                    "FT",
                    1,
                    {"awg": awg, "color": color},
                )
            )
            out.append(
                Item(
                    "wire",
                    "Marlow Electrical",
                    f"THHN-{awg}-{color}-500",
                    f"WIRE THHN {awg} AWG STR {color} 500FT RL",
                    "RL",
                    500,
                    {"awg": awg, "color": color},
                )
            )
    for length in ("4", "8", "11", "14"):
        for color in ("NAT", "BLK"):
            for lbs in ("50", "120"):
                if length == "4" and lbs == "120":
                    continue
                out.append(
                    Item(
                        "cable tie",
                        "Marlow Electrical",
                        f"BCT-{length}{lbs}-{color}",
                        f"CABLE TIE {length} IN {lbs}LB {'NATURAL' if color == 'NAT' else 'UV BLACK'} PK/100",
                        "PK",
                        100,
                        {"length": length, "lbs": lbs, "color": color},
                    )
                )
    return out


# --- abrasives, cutting, safety -------------------------------------------------------------


def consumables() -> list[Item]:
    out = []
    for dia, arbor in (("4-1/2", "7/8"), ("5", "7/8"), ("6", "7/8"), ("7", "7/8"), ("9", "7/8"), ("14", "1")):
        for thick in (".040", ".045", "1/16", "3/32", "1/8"):
            for t in ("1", "27"):
                code = f"{int(F(dia) * 10):03d}"
                tc = thick.replace(".", "").replace("/", "")
                out.append(
                    Item(
                        "cutoff wheel",
                        "Kestrel Abrasives",
                        f"KA-CW{code}-{tc}-T{t}",
                        f"WHEEL CUTOFF {dia} X {thick} X {arbor} TYPE {t} METAL",
                        "EA",
                        1,
                        {"dia": dia, "thick": thick, "arbor": arbor, "type": t},
                    )
                )
    for dia in ("4-1/2", "5", "7"):
        for grit in ("40", "60", "80", "120"):
            for grain, words in (("Z", "ZIRC"), ("C", "CERAMIC"), ("A", "ALUM OX")):
                for t in ("27", "29"):
                    out.append(
                        Item(
                            "flap disc",
                            "Kestrel Abrasives",
                            f"KA-FD{int(F(dia) * 10):03d}-{grit}{grain}-T{t}",
                            f"DISC FLAP {dia} X 7/8 {grit} GRIT {words} TYPE {t}",
                            "EA",
                            1,
                            {"dia": dia, "grit": grit, "grain": grain, "type": t},
                        )
                    )
    for n in range(4, 33):  # 1/16 .. 1/2 by 64ths
        drill = frac(Fraction(n, 64))
        for finish, words in (("BO", "HSS BLK OX"), ("CO", "COBALT M42"), ("TN", "HSS TIN")):
            out.append(
                Item(
                    "drill bit",
                    "Kestrel Abrasives",
                    f"KA-DJ{finish}-{n:02d}",
                    f"DRILL JOBBER {drill} {words} 135 SPLIT PT",
                    "EA",
                    1,
                    {"size": drill, "finish": finish},
                )
            )
    for mil in ("4", "6", "8"):
        for size in ("S", "M", "L", "XL", "2XL"):
            out.append(
                Item(
                    "glove",
                    "Ridgeway Safety",
                    f"RG-NIT{mil}-{size}",
                    f"GLOVE NITRILE DISP {mil}MIL PF BLU {size} BX/100",
                    "BX",
                    100,
                    {"kind": "nitrile", "mil": mil, "size": size},
                )
            )
    for level in ("A2", "A4", "A6"):
        for size in ("S", "M", "L", "XL"):
            out.append(
                Item(
                    "glove",
                    "Ridgeway Safety",
                    f"RG-CR{level[1]}-{size}",
                    f"GLOVE CUT RES ANSI {level} PU PALM {size}",
                    "PR",
                    1,
                    {"kind": "cut", "level": level, "size": size},
                )
            )
    for lens in ("CLR", "SMK", "AMB", "IO"):
        for af in ("", "AF"):
            out.append(
                Item(
                    "safety glasses",
                    "Ridgeway Safety",
                    f"RG-SG-{lens}{('-' + af) if af else ''}",
                    f"GLASSES SAFETY {lens} LENS{' ANTI-FOG' if af else ''} Z87+",
                    "EA",
                    1,
                    {"lens": lens, "af": af},
                )
            )
    return out


def hardware() -> list[Item]:
    out = []
    mk = "Kessler Fasteners"
    for dia, pitch in METRIC_THREADS:
        d = int(dia[1:])
        for mm in METRIC_LENGTHS:
            if mm < d * 2 or mm > d * 6:
                continue
            for finish in ("BO", "SS"):
                out.append(
                    Item(
                        "socket head cap screw",
                        mk,
                        f"CMS{'A' if finish == 'BO' else 'S'}-{dia}-{pitch}X{mm}",
                        f"SCR SOC HD CAP {dia}-{pitch} X {mm}MM {'CL12.9 ' if finish == 'BO' else 'A2 '}{FINISH_WORDS[finish]} BX/100",
                        "BX",
                        100,
                        {"system": "metric", "dia": dia, "pitch": pitch, "length": str(mm), "finish": finish},
                    )
                )
        for kind, code, words in (
            ("hex nut", "NMH", "NUT HEX CL8"),
            ("lock nut", "NML", "NUT LOCK NYLON INS CL8"),
            ("flat washer", "WMF", "WASHER FLAT DIN125"),
            ("lock washer", "WML", "WASHER LOCK SPLIT DIN127"),
        ):
            thread = f"-{pitch}" if "nut" in kind else ""
            out.append(
                Item(
                    kind,
                    mk,
                    f"{code}-{dia}{thread}-ZP",
                    f"{words} {dia}{thread} ZN BX/100",
                    "BX",
                    100,
                    {"system": "metric", "dia": dia, "tpi": pitch if thread else "", "finish": "ZP"},
                )
            )
    for dia, tpi in INCH_THREADS[:6]:
        for length in ("1/4", "3/8", "1/2", "3/4", "1", "1-1/4", "1-1/2", "2"):
            if F(length) < F(dia) / 2 or F(length) > F(dia) * 5:
                continue
            for finish in ("BO", "SS"):
                out.append(
                    Item(
                        "set screw",
                        mk,
                        f"CSS{'A' if finish == 'BO' else 'S'}-{_dia_code(dia)}{tpi}-{_len_code(length)}",
                        f"SCR SET SOC CUP PT {dia}-{tpi} X {length} {FINISH_WORDS[finish]} BX/100",
                        "BX",
                        100,
                        {"dia": dia, "tpi": str(tpi), "length": length, "finish": finish},
                    )
                )
    for dia, tpi in INCH_THREADS[:7]:
        for feet in ("3", "6", "12"):
            for finish in ("ZP", "PL", "SS"):
                out.append(
                    Item(
                        "threaded rod",
                        mk,
                        f"TR-{_dia_code(dia)}{tpi}-{feet}-{finish}",
                        f"ROD THREADED {dia}-{tpi} X {feet}FT {FINISH_WORDS[finish]}",
                        "EA",
                        1,
                        {"dia": dia, "tpi": str(tpi), "feet": feet, "finish": finish},
                    )
                )
    for dia in ("1/4", "3/8", "1/2", "5/8", "3/4"):
        for length in ("2-1/4", "2-3/4", "3", "3-3/4", "4-1/4", "5-1/2", "7"):
            if F(length) < F(dia) * 6 or F(length) > F(dia) * 14:
                continue
            for finish in ("ZP", "SS"):
                out.append(
                    Item(
                        "anchor",
                        mk,
                        f"WA-{_dia_code(dia)}-{_len_code(length)}-{finish}",
                        f"ANCHOR WEDGE {dia} X {length} {FINISH_WORDS[finish]} BX/{25 if F(dia) <= Fraction(1, 2) else 10}",
                        "BX",
                        25 if F(dia) <= Fraction(1, 2) else 10,
                        {"dia": dia, "length": length, "finish": finish},
                    )
                )
    for size in (
        "4",
        "6",
        "8",
        "10",
        "12",
        "16",
        "20",
        "24",
        "28",
        "32",
        "36",
        "40",
        "44",
        "48",
        "52",
        "56",
        "64",
        "72",
        "80",
        "88",
        "96",
        "104",
    ):
        for mat, words in (("SS", "ALL SS"), ("ZP", "ZN SCREW SS BAND")):
            out.append(
                Item(
                    "hose clamp",
                    "Pinecrest Hydraulics",
                    f"HCL-{size}-{mat}",
                    f"CLAMP HOSE WORM GEAR SAE {size} {words}",
                    "EA",
                    1,
                    {"size": size, "material": mat},
                )
            )
    for thread in ("1/8 NPT", "1/4-28 SAE", "M6X1", "M8X1"):
        for angle in ("STR", "45", "90"):
            tc = thread.replace("/", "").replace(" ", "").replace("-", "")
            out.append(
                Item(
                    "grease fitting",
                    "Kessler Fasteners",
                    f"GF-{tc}-{angle}",
                    f"FITTING GREASE {thread} {angle}",
                    "PK",
                    10,
                    {"thread": thread, "angle": angle},
                )
            )
    for n in (4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32):
        bore = frac(Fraction(n, 16))
        for finish in ("BO", "SS"):
            out.append(
                Item(
                    "shaft collar",
                    "Brannock Drive",
                    f"SC-{n:02d}-{finish}",
                    f"COLLAR SHAFT SET SCREW {bore} BORE {FINISH_WORDS[finish]}",
                    "EA",
                    1,
                    {"bore": bore, "finish": finish},
                )
            )
            out.append(
                Item(
                    "retaining ring",
                    "Kessler Fasteners",
                    f"RR-E{n:02d}-{finish}",
                    f"RING RETAINING EXT {bore} SHAFT {'SPRING STL' if finish == 'BO' else 'SS'} PK/25",
                    "PK",
                    25,
                    {"shaft": bore, "finish": finish},
                )
            )
    return out


def universe() -> list[Item]:
    items = (
        bearings()
        + fasteners()
        + hardware()
        + orings()
        + fluid_power()
        + valves()
        + belts()
        + electrical()
        + consumables()
    )
    seen: set[str] = set()
    unique = []
    for it in items:
        if it.mfr_pn not in seen:
            seen.add(it.mfr_pn)
            unique.append(it)
    return unique


def stocked_and_unstocked(seed: int = 7, size: int = 5000) -> tuple[list[Item], list[Item]]:
    """The catalog (exactly `size` items, with Harbor Line SKUs) and the items it doesn't carry."""
    items = universe()
    rng = random.Random(seed)
    rng.shuffle(items)
    stocked, unstocked = items[:size], items[size:]
    numbers = rng.sample(range(100000, 999999), size)
    for it, n in zip(stocked, numbers, strict=True):
        it.sku = f"HL-{n}"
    stocked.sort(key=lambda i: (i.category, i.mfr, i.mfr_pn))
    return stocked, unstocked
