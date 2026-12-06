"""Local OCR with Tesseract, keeping each word's box and confidence.

Before OCR the page is straightened (projection-profile deskew), and long horizontal and vertical
rules (table borders) are painted out: Tesseract reads a bordered cell edge as "|" or "l" and loses
short values such as a quantity or a unit next to it. Boxes are in the straightened page's frame;
`Page.rotation` records the angle so a viewer can draw them on the same image.
Results are cached by file hash and page, so a recorded run replays against the same words.
"""

from __future__ import annotations

import csv
import hashlib
import io
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from PIL import Image

from ..doc import Word

DPI = 300
RULE_MIN_PX = 120  # a dark run this long (0.4 in at 300 dpi) is a table rule, not a character
CACHE_VERSION = "t4"


class OcrUnavailable(RuntimeError):
    pass


def _runs(mask: np.ndarray, k: int, fill: float = 0.95) -> np.ndarray:
    """Pixels inside a horizontal window of k pixels that is at least `fill` dark. Scans break a thin
    rule into dashes, so the window tolerates gaps; text never fills 80% of a 0.3 in strip."""
    c = np.cumsum(mask, axis=1, dtype=np.int32)
    full = np.zeros(mask.shape, dtype=np.int32)
    full[:, k:] = (c[:, k:] - c[:, :-k]) >= int(k * fill)  # window (x-k, x] is mostly dark
    cf = np.cumsum(full, axis=1, dtype=np.int32)
    ahead = np.concatenate([cf[:, k:], np.repeat(cf[:, -1:], k, axis=1)], axis=1) - cf
    return ahead > 0


def _thin(mask: np.ndarray, d: int) -> np.ndarray:
    """Keep run pixels with no run pixel d rows above or below: a rule is thin, a bold letter is not."""
    up = np.zeros_like(mask)
    down = np.zeros_like(mask)
    up[d:, :] = mask[:-d, :]
    down[:-d, :] = mask[d:, :]
    return mask & ~up & ~down


def remove_rules(img: Image.Image) -> Image.Image:
    a = np.asarray(img.convert("L"))
    dark = a < 175
    horizontal = _thin(_runs(dark, RULE_MIN_PX), 6)
    vertical = _thin(_runs(dark.T, RULE_MIN_PX), 6).T
    rules = (horizontal | vertical) & (a < 215)
    grown = rules.copy()  # erase the blurred halo either side of a rule as well
    for shift in (1, 2):
        grown[shift:, :] |= rules[:-shift, :]
        grown[:-shift, :] |= rules[shift:, :]
        grown[:, shift:] |= rules[:, :-shift]
        grown[:, :-shift] |= rules[:, shift:]
    out = a.copy()
    out[grown] = 255
    return Image.fromarray(out)


def estimate_skew(img: Image.Image, limit: float = 3.0) -> float:
    """The rotation (degrees) that makes text rows horizontal: the angle whose row profile is sharpest."""
    small = img.convert("L").reduce(4)

    def sharpness(angle: float) -> float:
        a = np.asarray(small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)) < 160
        return float(np.var(a.sum(axis=1)))

    coarse = max((x / 10 for x in range(int(-limit * 10), int(limit * 10) + 1)), key=sharpness)
    return max((coarse + x / 50 for x in range(-5, 6)), key=sharpness)


def straighten(img: Image.Image) -> tuple[Image.Image, float]:
    angle = round(estimate_skew(img), 2)
    if abs(angle) < 0.05:
        return img, 0.0
    return img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255), angle


def render_page(path: Path, index: int, dpi: int = DPI) -> Image.Image:
    doc = pdfium.PdfDocument(str(path))
    try:
        return doc[index].render(scale=dpi / 72).to_pil().convert("L")
    finally:
        doc.close()


def tesseract_tsv(img: Image.Image) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise OcrUnavailable(
            "This PDF is a scan and Tesseract is not installed. Install it (brew install tesseract, "
            "or apt-get install tesseract-ocr) or pass an --ocr-cache that already holds this file."
        )
    buf = io.BytesIO()
    img.save(buf, "PNG")
    res = subprocess.run(
        [exe, "stdin", "stdout", "--psm", "6", "-l", "eng", "tsv"],
        input=buf.getvalue(),
        capture_output=True,
        check=True,
    )
    return res.stdout.decode("utf-8")


def parse_tsv(tsv: str, scale: float) -> list[Word]:
    words = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text or not any(ch.isalnum() for ch in text):
            continue  # pure punctuation is what is left of a table rule
        x, y, w, h = (float(row[k]) / scale for k in ("left", "top", "width", "height"))
        words.append(Word(text=text, x0=x, y0=y, x1=x + w, y1=y + h, conf=float(row["conf"])))
    return words


def cache_key(path: Path, index: int) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return f"{digest}-p{index + 1}-{CACHE_VERSION}.tsv"


def ocr_page(path: Path, index: int, cache: Path | None) -> tuple[list[Word], float]:
    """Words in points on the straightened page, and the rotation that straightened it."""
    scale = DPI / 72
    cached = cache / cache_key(path, index) if cache else None
    if cached and cached.exists():
        head, _, tsv = cached.read_text(encoding="utf-8").partition("\n")
        return parse_tsv(tsv, scale), float(head.removeprefix("# rotation "))
    img, angle = straighten(render_page(path, index))
    tsv = tesseract_tsv(remove_rules(img))
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(f"# rotation {angle}\n{tsv}", encoding="utf-8")
    return parse_tsv(tsv, scale), angle
