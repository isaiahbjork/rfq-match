"""`rfq-match site`: the review screen, the accuracy report and the bad-reads page as a static site.

In the static build, review decisions are kept in the browser (localStorage) and exports are made
in the page; `rfq-match serve` is the same screen with decisions saved to SQLite.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .bundle import docs_bundle, page_image, run_bundle
from .config import Settings
from .match.catalog import Catalog
from .pipeline import Run

STATIC = Path(__file__).parent / "review"


MARKER = ".rfq-match-site"  # written into every build, so a rebuild only ever deletes a previous build


class SiteError(ValueError):
    pass


def build(s: Settings, run_names: list[str], out: Path, base_url: str = "") -> None:
    if out.exists():
        if any(out.iterdir()) and not (out / MARKER).exists():
            raise SiteError(f"{out} exists and is not an rfq-match site; choose an empty or new folder")
        shutil.rmtree(out)
    shutil.copytree(STATIC, out)
    (out / MARKER).write_text("built by rfq-match site\n", encoding="utf-8")
    (out / "data").mkdir()
    (out / "pages").mkdir()
    cat = Catalog.load(s.sample / "catalog.csv")
    labels = json.loads((s.sample / "labels.json").read_text(encoding="utf-8"))
    runs = [Run.load(s.run_path(n)) for n in run_names]
    (out / "data" / "docs.json").write_text(
        json.dumps(docs_bundle(runs[0], labels), separators=(",", ":")), encoding="utf-8"
    )
    for r in runs:
        (out / "data" / f"run-{r.name}.json").write_text(
            json.dumps(run_bundle(r, cat, labels), separators=(",", ":")), encoding="utf-8"
        )
    regressions = Path("tests/regressions.json")
    config = {
        "mode": "static",
        "runs": run_names,
        "fixed": json.loads(regressions.read_text(encoding="utf-8")) if regressions.exists() else [],
    }
    (out / "data" / "config.json").write_text(json.dumps(config), encoding="utf-8")
    for d in runs[0].docs:
        if d.doc.kind in ("pdf", "scan"):
            for p in d.doc.pages:
                (out / "pages" / f"{d.doc.id}-p{p.number}.webp").write_bytes(
                    page_image(Path(d.doc.path), p.number - 1, p.rotation)
                )
    og = Path("docs/og.png")
    if og.exists():
        shutil.copy(og, out / "og.png")
    index = out / "index.html"
    base = base_url.rstrip("/") + "/" if base_url else ""
    index.write_text(index.read_text(encoding="utf-8").replace("{{BASE_URL}}", base), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
