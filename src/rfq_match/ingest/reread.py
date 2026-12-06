"""A second and third read of a scanned quantity, so a confident misread does not reach the quote.

Tesseract reads the whole page in one pass. When it reads 100 as 400 at confidence 89, the number
looks like any other quantity to every text check. So each quantity a line relies on is cropped from
the same straightened page, enlarged, and read again twice with digits only: once as a single text
line and once as a single word (page segmentation modes 7 and 8). When neither re-read agrees with
the page read, the line goes to a person. Requiring both to disagree keeps the false alarms down:
a lone 8 on a fax often comes back empty in one mode and right in the other.

Re-reads are cached per file like the page OCR, so a recorded run replays without Tesseract.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

from .ocr import DPI, OcrUnavailable, remove_rules, render_page

CACHE_VERSION = "r1"
MODES = (7, 8)
PAD_PX = 6  # around the word box, at 300 dpi
ENLARGE = 2


def _digits(img: Image.Image, psm: int) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise OcrUnavailable(
            "A scanned quantity needs a second read and Tesseract is not installed "
            "(brew install tesseract, or apt-get install tesseract-ocr)."
        )
    buf = io.BytesIO()
    img.save(buf, "PNG")
    res = subprocess.run(
        [exe, "stdin", "stdout", "--psm", str(psm), "-c", "tessedit_char_whitelist=0123456789"],
        input=buf.getvalue(),
        capture_output=True,
        check=True,
    )
    return "".join(ch for ch in res.stdout.decode("utf-8") if ch.isdigit())


class Rereader:
    """Re-reads boxes (in points, on the straightened page) of one scanned PDF."""

    def __init__(self, path: Path, rotations: dict[int, float], cache: Path | None) -> None:
        self.path, self.rotations = path, rotations
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        self.cache_file = cache / f"{digest}-reread-{CACHE_VERSION}.json" if cache else None
        self.cached: dict[str, list[str]] = (
            json.loads(self.cache_file.read_text(encoding="utf-8"))
            if self.cache_file and self.cache_file.exists()
            else {}
        )
        self.pages: dict[int, Image.Image] = {}
        self.dirty = False

    def _page(self, number: int) -> Image.Image:
        if number not in self.pages:
            img = render_page(self.path, number - 1)
            angle = self.rotations.get(number, 0.0)
            if angle:
                img = img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
            self.pages[number] = remove_rules(img)
        return self.pages[number]

    def read(self, page: int, box: tuple[float, float, float, float]) -> list[str]:
        """The digits each mode reads in the box ("" when a mode reads nothing)."""
        key = f"p{page}:" + ",".join(f"{v:.1f}" for v in box)
        if key not in self.cached:
            s = DPI / 72
            x0, y0, x1, y1 = (round(v * s) for v in box)
            crop = self._page(page).crop((x0 - PAD_PX, y0 - PAD_PX, x1 + PAD_PX, y1 + PAD_PX))
            crop = crop.resize((crop.width * ENLARGE, crop.height * ENLARGE), Image.Resampling.LANCZOS)
            crop = ImageOps.expand(crop, 20, fill=255)
            self.cached[key] = [_digits(crop, m) for m in MODES]
            self.dirty = True
        return self.cached[key]

    def save(self) -> None:
        if self.dirty and self.cache_file:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps(self.cached, indent=0, sort_keys=True) + "\n", encoding="utf-8")
            self.dirty = False
