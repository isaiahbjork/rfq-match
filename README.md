# rfq-match

Documents in, matched line items out: RFQ extraction and catalog matching with accuracy you can measure. Python, Claude, local OCR.

<p align="center"><img src="docs/flow.gif" width="900" alt="The review screen. A scanned RFQ with each extracted field boxed on the page; the line items beside it, most auto-accepted. A reviewer steps through the lines flagged for review: a part number OCR misread, a size the catalog doesn't stock. Then the accuracy report and the bad-reads page."></p>

**[Open the review screen](https://isaiahbjork.github.io/rfq-match/)** (a run recorded with Claude, on sample data; no sign-in) · [Accuracy](https://isaiahbjork.github.io/rfq-match/#/accuracy) · [Bad reads](https://isaiahbjork.github.io/rfq-match/#/bad-reads)

- **Every field boxed on its page.** PDF forms, scanned PDFs (Tesseract, locally), spreadsheets, ERP CSV exports and emails all become positioned words. Claude lists each line item with the line numbers it came from, and code finds every value among those words. A part number, quantity or date the page does not contain is flagged, and the line waits for a person.
- **Matches you can check.** Part numbers are normalized (separators, maker prefixes, leading zeros, bearing seal suffixes, cross-reference numbers), candidates come from part-number keys and IDF-weighted description tokens, and Claude picks among the top five with a one-sentence reason, or says "no match" when the distributor doesn't stock it.
- **Accuracy measured, not claimed.** 80 labeled RFQs: the confidence model and its auto-accept threshold are fit on 40, and every number below comes from the other 40. Lines under the line go to a keyboard-driven review screen; decisions export to CSV and ERP-ready JSON.

The worked example is Harbor Line Supply, the industrial distributor from [handrail](https://github.com/isaiahbjork/handrail) (sample data; every company is invented and uses a reserved `.example` domain). It stocks 5,000 items: bearings, fasteners, o-rings, hydraulic and pneumatic fittings, belts, fuses, abrasives, safety gear. Eleven customers send requests for quotation the way customers do: PDF forms in three layouts, office scans and faxes, spreadsheets with the header on row 6, ERP exports full of their own item numbers, and emails ("could use six", "same brand as last order is fine", a quoted thread from last month). A fifth of the lines ask for something Harbor Line doesn't carry, usually one size, grade or finish away from something it does.

## Results

40 held-out RFQs, 331 lines. Each cell is **Claude** · rules baseline.

| Documents | RFQs | Lines | Field accuracy | Top-1 match | Auto-accepted | Correct when auto-accepted |
|---|---:|---:|---:|---:|---:|---:|
| PDF forms | 10 | 109 | 99.6% · 100.0% | 100.0% · 88.1% | 73.4% · 52.3% | 80/80 · 57/57 |
| Scanned PDFs | 10 | 100 | 97.6% · 86.4% | 98.0% · 62.0% | 50.0% · 21.0% | 49/50 · 21/21 |
| Spreadsheets and CSV | 10 | 75 | 100.0% · 100.0% | 100.0% · 81.3% | 70.7% · 45.3% | 53/53 · 34/34 |
| Emails | 10 | 47 | 99.2% · 68.9% | 100.0% · 55.3% | 78.7% · 27.7% | 37/37 · 13/13 |
| **All** | 40 | 331 | **99.0%** · 91.5% | **99.4%** · 74.0% | **66.5%** · 37.8% | **219/220** · 125/125 |

- **Field accuracy**: part number, description, quantity, unit and need-by date against the labels. A line the run never extracted counts as five wrong fields.
- **Top-1 match**: the SKU is one the label accepts (any maker's version when the customer named none), or the run said "no match" for a line Harbor Line doesn't stock. 75 of the 76 unstocked lines were correctly left unmatched.
- **Auto-accepted**: lines that went straight through with no person, and how many of those were right: the right item, quantity and unit, since that is what reaches the quote.

Claude here is `claude-haiku-5-5` reading the documents and `claude-sonnet-5-5` choosing among candidates. The recorded run covers all 80 RFQs: 160 calls, 491K input and 147K output tokens, **$1.17**. The rules baseline is a header-to-columns table reader and a few email patterns, with the same matcher and a deterministic picker; it is not a model, it costs nothing, and it shows where rules stop: emails written as sentences, and scans.

What the Claude run still gets wrong on the test split, 18 of 331 lines: seven part numbers misread on scans (`6910-22` for `6910-2Z`, `8RK5.20.6` for `BRK5.20.6`), two emails where `C3` went into the description instead of the part number, two belts whose whole text went into the part number, three quantities and two units misread on scans, one size OCR turned from 1-1/4 into 4-1/4 (so no match), and one line matched to an item the label says isn't stocked. Fifteen of the 18 went to a person. Three were auto-accepted with the right item: the two belts, which change nothing on the quote, and one office scan where OCR read a quantity of 100 as 400 with high confidence. That last one is the line that would have gone out wrong. Each miss is on the [bad-reads page](https://isaiahbjork.github.io/rfq-match/#/bad-reads) with its page crop, the OCR text and the model's output.

## Quickstart

Python 3.12 and [uv](https://docs.astral.sh/uv/). No API key needed.

```sh
git clone https://github.com/isaiahbjork/rfq-match && cd rfq-match && uv sync
uv run rfq-match run --extractor claude --picker claude --name claude   # replays the recorded Claude run
uv run rfq-match eval --run claude                                     # the table above, from the test split
```

`uv run rfq-match run` runs the rules baseline instead. `uv run rfq-match serve --run claude` opens the review screen on localhost with decisions saved to SQLite; `rfq-match export --run claude --format erp` writes the decided lines as JSON. `rfq-match read FILE` prints any document the way the extractor sees it.

Scans read from the committed OCR cache, so Tesseract is only needed for new scanned documents (`brew install tesseract` or `apt-get install tesseract-ocr`).

## How it works

```mermaid
flowchart LR
  F["PDF · scan · xlsx · csv · eml"] --> I["ingest<br/>positioned words, OCR with deskew"]
  I --> X{"extract"}
  X -->|rules| R["header to columns,<br/>email patterns"]
  X -->|Claude Haiku 5.5| H["items + cited line ids"]
  R --> G["locate every value<br/>in its cited words"]
  H --> G
  G --> C["candidates: part-number keys,<br/>IDF description tokens"]
  C --> P{"pick"}
  P -->|rules| PR["top candidate if unambiguous"]
  P -->|Claude Sonnet 5.5| PS["one of five, or none, with a reason"]
  PR --> D["checks + calibrated confidence"]
  PS --> D
  D -->|clears every check| A["auto-accept"]
  D -->|anything else| V["review screen"]
  A --> E["CSV · ERP JSON"]
  V --> E
```

`src/rfq_match/` is about 3,500 lines, plus the review screen (900 lines of HTML, CSS and JavaScript with no build step) and the sample generator.

| Module | What it does |
|---|---|
| [`ingest/`](src/rfq_match/ingest) | Every input becomes one [`Document`](src/rfq_match/doc.py): pages of positioned words grouped into lines (points for PDFs, cells for sheets, characters for email). Scans are rendered at 300 dpi, straightened by projection profile, stripped of table rules and read by Tesseract, keeping each word's confidence. |
| [`extract/`](src/rfq_match/extract) | The rules extractor, the Claude extractor (structured output: items with the line ids they came from) and [`locate.py`](src/rfq_match/extract/locate.py), which finds each value among the cited words or flags it. |
| [`match/normalize.py`](src/rfq_match/match/normalize.py) | Part-number keys and canonical description tokens: "hex bolt", "HHCS" and "hex cap screw" are one thing; `1 1/2`, `1.5` and `1-1/2"` are one size; `-8` on a hydraulic line is 1/2; `3/8 tube x 1/4 NPT` keeps its order. |
| [`match/retrieve.py`](src/rfq_match/match/retrieve.py) | Top five candidates with their evidence: whole or stem part-number hit, how much of the line each covers, which sizes and which material or finish words it lacks. Every iteration is sorted, so candidates are identical on every machine. |
| [`match/pick.py`](src/rfq_match/match/pick.py) | The rules picker and the Claude picker (one call per document, reason written before the SKU). |
| [`match/confidence.py`](src/rfq_match/match/confidence.py) | A nine-signal logistic model fit on the tune split, and the lowest threshold that keeps the tune split's accepted picks at least 99% right. |
| [`pipeline.py`](src/rfq_match/pipeline.py) | Runs a document end to end and decides: auto-accept or review, with the reasons. Converts the customer's unit to the catalog's (250 EA of a box of 100 is 3 BX). |
| [`llm.py`](src/rfq_match/llm.py) | Claude calls recorded to tapes and replayed without a key; a replay whose request differs stops and says what changed. Spend is capped per run. |
| [`report.py`](src/rfq_match/report.py), [`evaluate.py`](src/rfq_match/evaluate.py) | Alignment of extracted lines to labeled ones, the accuracy table, and every miss for the bad-reads page. |
| [`server.py`](src/rfq_match/server.py), [`store.py`](src/rfq_match/store.py), [`exporter.py`](src/rfq_match/exporter.py), [`review/`](src/rfq_match/review) | The review screen (FastAPI locally, static on Pages), decisions in SQLite, CSV and ERP JSON exports. |

## Why it's built this way

**One shape for every input.** A fax, a spreadsheet cell and an email line are all positioned words. Extraction, grounding, review highlighting and the exports' source boxes work the same way on all of them, and adding a format means writing one reader.

**The model cites; code checks.** Claude returns each item with the ids of the lines it came from, and nothing else about position. Code then looks for every value among those lines' words, tolerating OCR noise in text but not in numbers. That gives every field a box on the page without asking a model for coordinates, and it turns "the model made up a quantity" into a flag instead of an order.

**Retrieval in code, judgment in the model.** Normalizing part numbers and ranking 5,000 items is deterministic and testable, so it is code. Deciding whether "1/2 x 4-1/2 hex head cap screw grade 5 zinc" means the coarse-thread item, or whether an Ostrava 6202-2Z is the same part as a Tamsen TB6202-ZZ, is judgment, so Claude makes it, from five candidates, and writes down the deciding detail before it names the SKU. Writing the reason first fixed a class of misses where the reason said "not offered" and the SKU field said otherwise.

**Checks a model can't argue with.** A line goes to a person if any value isn't in its source, if OCR was unsure of a value (confidence under 60), if the pick isn't retrieval's choice, if the item lacks a size or a material, grade or finish word the customer wrote, if the written part number is a near miss of the item's (`600322` beside `6003ZZ`), if the unit doesn't convert, or if the pack is far bigger than the quantity asked. On the Claude run these checks, not the confidence score, decide most reviews: Claude's picks were 99.3% right on the tune split, so the 99% threshold keeps every pick. On the rules run the confidence model does the work (it keeps 76% of picks).

**Recorded runs replay exactly.** The tapes hold each request and the model's output, never headers or keys. A replay recomputes everything and checks each request against the recording byte for byte, so CI catches any code change that alters what the models see, and scores the run. `rfq-match record` re-records only the calls whose request changed.

## Accuracy, honestly

- The 80 RFQs, their wording and the synonym tables were written by the same person, so the tables cover this sample's vocabulary by construction. With perfect extraction, retrieval puts a correct item first on all 540 stocked lines; that says the tables are complete for this sample, not for your customers. Label a few weeks of your own RFQs before trusting a number.
- The confidence model and its threshold saw only the tune split. The checks above and two prompt rules (bearing suffixes, o-ring durometer) were written while reading misses on all 80 documents, test split included. The single wrong auto-accept on the test split partly reflects that; the honest test is a fresh labeled batch.
- No text check catches a digit OCR misreads with confidence: 400 for 100 looks like any other quantity. If a wrong quantity costs more than a review, send every scanned line to review (the screen makes that a keystroke per line) or add a second OCR engine and flag disagreements.
- Labels follow distributor conventions that are stated in the picker's prompt: an unstated material is plain steel, an unstated bearing seal is open, a thread without a pitch is coarse, a maker's prefix names that maker. A shop with other conventions needs other labels and other rules.
- 331 test lines is enough to see the difference between Claude and rules (99.4% against 74.0% top-1), not to tell 99.4% from 98.5%.

## Live runs and recordings

Put `ANTHROPIC_API_KEY` in `.env` (see [`.env.example`](.env.example)).

```sh
uv run rfq-match run --extractor claude --picker claude --mode live    # a live run, nothing recorded
uv run rfq-match record                                                # all 80 RFQs; tapes in recordings/
uv run rfq-match tune --run claude                                     # refit confidence on the tune split
uv run rfq-match eval --run claude
```

A full recording is 80 Haiku calls ($0.07) and 80 Sonnet calls ($1.10), about three minutes with six documents in parallel. `RFQ_MATCH_MAX_USD` (default $10) caps a run. `RFQ_MATCH_EXTRACT_MODEL` and `RFQ_MATCH_PICK_MODEL` change the models; the calibration is per pair of models, so `tune` again after changing either.

## Your own documents and catalog

```sh
uv run rfq-match run --extractor claude --picker claude --mode live --docs ~/rfqs --name mine
uv run rfq-match serve --run mine
```

The catalog is a CSV with `sku, mfr, mfr_pn, description, uom` (and optionally `pack_qty, category, alt_pns`); point `RFQ_MATCH_SAMPLE` at a folder holding yours. The shipped calibration was fit on the sample; for your own numbers, label your documents in the same `labels.json` shape ([data/sample/labels.json](data/sample/labels.json)), split them into tune and test, and run `tune` and `eval`. Synonyms and maker conventions live in [`normalize.py`](src/rfq_match/match/normalize.py).

## Limits

- The sample is 80 documents generated from one catalog. Real RFQs bring layouts, abbreviations and handwriting this sample doesn't have.
- OCR is Tesseract. It reads clean office scans well and faxes poorly; there is no handwriting support, and cloud OCR (Azure, Textract) is not wired in. A scanned page that Tesseract mangles shows up as review flags, not as silent errors, but it still costs a person's time.
- Email attachments are not opened; forward the attachment as its own file. HTML email is reduced to text.
- One catalog, read from CSV. There is no ERP connector; the JSON export is shaped for import (SKU, quantity in the selling unit, need-by date, the source box).
- The local review screen has no accounts: decisions carry the name the reviewer types, and the server binds to localhost. On the static site, decisions stay in your browser.
- No embeddings. Candidates come from part-number keys and description tokens; a catalog described in very different words from its customers needs synonyms or an embedding stage.

## Layout

```
src/rfq_match/          ingest, extract, match, pipeline, report, server, CLI
src/rfq_match/review/   the review screen (static HTML, CSS and JavaScript)
src/rfq_match/sample/   the generator for the catalog and the 80 labeled RFQs
data/sample/            catalog.csv, labels.json, the RFQ files and their OCR cache
recordings/             the recorded Claude run, one tape per document and step
calibration/            the fitted confidence models
tests/                  unit tests, a regression test per fixed miss, both runs end to end
```

MIT license. Built by [Isaiah Bjorklund](https://isaiahbjork.com).
