"""rfq-match command line. `rfq-match --help` lists the commands."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from .config import Settings
from .ingest import UnsupportedFile, ingest
from .llm import LLM, LLMError
from .match.catalog import Catalog
from .match.confidence import Calibration, fit
from .match.pick import ClaudePicker, RulesPicker
from .pipeline import Extractor, RulesExtractor, Run, config_name, recalibrate
from .pipeline import run as run_pipeline
from .report import evaluate, markdown

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Documents in, matched line items out: RFQ extraction and catalog matching you can measure.",
)


def _settings() -> Settings:
    return Settings.from_env()


def _labels(s: Settings) -> dict[str, Any]:
    return json.loads((s.sample / "labels.json").read_text(encoding="utf-8"))


def _load_run(s: Settings, name: str) -> Run:
    path = s.run_path(name)
    if not path.exists():
        raise typer.BadParameter(f"no run named {name!r} in {path.parent}; start one with `rfq-match run`")
    return Run.load(path)


def _calibration(s: Settings, config: str) -> Calibration | None:
    path = s.calibration / f"{config}.json"
    if not path.exists():
        return None
    try:
        return Calibration.load(path)
    except ValueError as e:
        typer.echo(f"  {e}; until then every pick goes to review", err=True)
        return None


@app.command()
def read(path: Path) -> None:
    """Print a document as the extractor sees it: numbered lines, table cells split by ' | '."""
    s = _settings()
    inside_sample = path.resolve().is_relative_to((s.sample / "rfqs").resolve())
    try:
        doc = ingest(path, ocr_cache=s.sample / "ocr" if inside_sample else s.workspace / "ocr")
    except UnsupportedFile as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(f"{doc.id}: {doc.kind}, {len(doc.pages)} page(s), {len(doc.lines)} lines")
    typer.echo(doc.render_for_model())


@app.command()
def run(
    extractor: Annotated[str, typer.Option(help="rules, or claude (the extract model)")] = "rules",
    picker: Annotated[str, typer.Option(help="rules, or claude (the pick model)")] = "rules",
    mode: Annotated[str, typer.Option(help="replay (recorded tapes, no key), live, or record")] = "replay",
    docs: Annotated[Path | None, typer.Option(help="a folder of your own RFQs instead of the sample set")] = None,
    name: Annotated[str | None, typer.Option(help="run name; defaults to rules or claude")] = None,
) -> None:
    """Extract and match every RFQ, then save the run for eval, review and export."""
    s = _settings()
    if mode not in ("replay", "live", "record"):
        raise typer.BadParameter("--mode is replay, live or record")
    cat = Catalog.load(s.sample / "catalog.csv")
    llm = LLM(mode, s.recordings, max_usd=s.max_usd)  # type: ignore[arg-type]
    ex: Extractor = RulesExtractor()
    if extractor == "claude":
        from .extract.claude import ClaudeExtractor

        ex = ClaudeExtractor(llm, s.extract_model)
    pk = ClaudePicker(cat, llm, s.pick_model) if picker == "claude" else RulesPicker(cat)
    if docs:
        files = sorted((p.stem, p) for p in docs.iterdir() if p.suffix.lower() in (".pdf", ".xlsx", ".csv", ".eml"))
        ocr = s.workspace / "ocr"
    else:
        files = [(k, s.sample / v["file"]) for k, v in _labels(s).items()]
        ocr = s.sample / "ocr"
    if not files:
        raise typer.BadParameter(f"no .pdf, .xlsx, .csv or .eml files in {docs}")
    cfg = config_name(ex.name, pk.name)
    both_claude = extractor == "claude" and picker == "claude"
    name = name or ("rules" if cfg == "rules-rules" else "claude" if both_claude else cfg)
    try:
        r = run_pipeline(
            name,
            files,
            cat,
            ex,
            pk,
            _calibration(s, cfg),
            ocr,
            workers=1 if mode == "replay" else 6,
            attach_dir=s.workspace / "attachments" / name,
        )
    except LLMError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    r.usage = {m: u.__dict__ for m, u in llm.usage.items()}
    r.save(s.run_path(name))
    lines = sum(len(d.lines) for d in r.docs)
    auto = sum(ln.decision == "auto" for d in r.docs for ln in d.lines)
    typer.echo(f"{name}: {len(r.docs)} documents, {lines} lines, {auto} auto-accepted, {lines - auto} to review")
    for f in r.failures:
        typer.echo(f"  could not read {f.file}: {f.error}", err=True)
    for model, u in llm.usage.items():
        typer.echo(
            f"  {model}: {u.calls} calls, {u.input_tokens:,} in / {u.output_tokens:,} out tokens, ${u.cost_usd:.4f}"
        )
    if not r.calibration:
        typer.echo(f"  no calibration for {cfg} yet: run `rfq-match tune --run {name}`")


@app.command()
def record() -> None:
    """Record the Claude run: every sample RFQ through the extract and pick models, tapes written to recordings/.
    Tapes whose request is unchanged are kept, so only new or changed documents are paid for."""
    run(extractor="claude", picker="claude", mode="record", docs=None, name="claude")


@app.command()
def tune(run_name: Annotated[str, typer.Option("--run")] = "rules") -> None:
    """Fit the confidence model and the 99%-precision threshold on the tune split, then re-decide the run."""
    s = _settings()
    r = _load_run(s, run_name)
    labels = _labels(s)
    from .evaluate import align

    xs, ys = [], []
    for d in r.docs:
        lab = labels.get(d.doc.id)
        if not lab or lab["split"] != "tune":
            continue
        gold = lab["lines"]
        pairs = align([ln.extracted for ln in d.lines], gold)
        for i, j in pairs:
            if i is None or d.lines[i].pick.sku is None:
                continue
            ln = d.lines[i]
            ok = (
                j is not None
                and ln.pick.sku in gold[j]["expected"]
                and ln.extracted.qty.value == gold[j]["qty"]
                and ln.extracted.uom.value == gold[j]["uom"]
            )
            xs.append(ln.features)
            ys.append(ok)
    cal = fit(r.config, xs, ys)
    cal.save(s.calibration / f"{r.config}.json")
    recalibrate(r, cal)
    r.save(s.run_path(run_name))
    typer.echo(
        f"{r.config}: fit on {cal.tune_lines} picked tune lines; auto-accept at confidence >= {cal.threshold:.3f} "
        f"keeps {cal.tune_accepted:.0%} of picks at {cal.tune_precision:.1%} precision on tune"
    )


@app.command("eval")
def eval_(
    run_name: Annotated[str, typer.Option("--run")] = "rules",
    split: Annotated[
        str, typer.Option(help="fresh (the batch made after the code froze), test, tune, or all")
    ] = "fresh",
    out: Annotated[Path | None, typer.Option(help="write the full report (with every miss) as JSON")] = None,
    min_top1: Annotated[float, typer.Option(help="fail below this top-1 match accuracy")] = 0.0,
    min_auto_precision: Annotated[float, typer.Option(help="fail below this precision on auto-accepted lines")] = 0.0,
) -> None:
    """Score a run against the labels: field accuracy, top-1 match and auto-accept precision per document type."""
    s = _settings()
    r = _load_run(s, run_name)
    rep = evaluate(r, _labels(s), None if split == "all" else split)
    typer.echo(f"{r.name} ({r.extractor} extracting, {r.picker} picking), {rep['split']} split\n")
    typer.echo(markdown(rep))
    crit = sum(c["critical"] for c in rep["cases"])
    typer.echo(f"\n{len(rep['cases'])} labeled lines with a problem; {crit} of them were auto-accepted (critical).")
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    total = rep["rows"][-1]
    failed = []
    if total["top1"] < min_top1:
        failed.append(f"top-1 {total['top1']:.3f} < {min_top1}")
    if total["auto"] and total["auto_precision"] < min_auto_precision:
        failed.append(f"auto-accept precision {total['auto_precision']:.3f} < {min_auto_precision}")
    if failed:
        typer.echo("FAILED: " + "; ".join(failed), err=True)
        raise typer.Exit(1)


@app.command()
def export(
    run_name: Annotated[str, typer.Option("--run")] = "rules",
    fmt: Annotated[
        str, typer.Option("--format", help="csv (every line) or erp (accepted lines, ERP-ready JSON)")
    ] = "csv",
    out: Annotated[Path | None, typer.Option(help="file to write; stdout when omitted")] = None,
) -> None:
    """Export a run with any review decisions applied."""
    from .exporter import to_csv_rows, to_erp
    from .store import Reviews

    s = _settings()
    r = _load_run(s, run_name)
    cat = Catalog.load(s.sample / "catalog.csv")
    reviews = Reviews(s.workspace / "review.db").for_run(run_name)
    if fmt == "erp":
        text = json.dumps(to_erp(r, cat, reviews), indent=1)
    elif fmt == "csv":
        rows = to_csv_rows(r, cat, reviews)
        target = out.open("w", newline="", encoding="utf-8") if out else sys.stdout
        w = csv.DictWriter(target, fieldnames=list(rows[0]) if rows else ["doc"])
        w.writeheader()
        w.writerows(rows)
        if out:
            target.close()
        return
    else:
        raise typer.BadParameter("--format is csv or erp")
    if out:
        out.write_text(text, encoding="utf-8")
    else:
        typer.echo(text)


@app.command()
def serve(
    run_name: Annotated[str, typer.Option("--run")] = "rules",
    port: Annotated[int, typer.Option()] = 8040,
) -> None:
    """The review screen on localhost: the document with boxes, the rows, the candidates; decisions saved to SQLite."""
    import uvicorn

    from .server import create_app

    s = _settings()
    _load_run(s, run_name)
    typer.echo(f"review {run_name} at http://127.0.0.1:{port}/")
    uvicorn.run(create_app(s, run_name), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def site(
    out: Annotated[Path, typer.Option()] = Path("_site"),
    runs: Annotated[str, typer.Option(help="comma-separated run names to publish")] = "claude,rules",
    base_url: Annotated[str, typer.Option(help="absolute URL the site is served at, for link previews")] = "",
) -> None:
    """Build the static review screen and reports for GitHub Pages."""
    from .site import SiteError, build

    s = _settings()
    names = [n for n in runs.split(",") if n and s.run_path(n).exists()]
    if not names:
        raise typer.BadParameter(f"none of {runs} exist; run them first")
    try:
        build(s, names, out, base_url)
    except SiteError as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(f"site for {', '.join(names)} -> {out}")


@app.command()
def generate(out: Annotated[Path, typer.Option()] = Path("data/sample")) -> None:
    """Rebuild the sample catalog and the 120 labeled RFQs (byte for byte, except scans on another platform)."""
    from .sample.generate import build

    build(out)


def main() -> None:  # pragma: no cover
    app()
