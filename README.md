# rfq-match

Documents in, matched line items out: RFQ extraction and catalog matching with accuracy you can measure. Python, Claude, local OCR.

<p align="center"><img src="docs/flow.gif" width="900" alt="The review screen. A faxed RFQ with each extracted field boxed on the page; the line items beside it, most auto-accepted. A reviewer steps to a part number OCR misread and accepts the pick by keyboard. A scanned quantity OCR read as 40 is flagged because a second read of the cell says 10. Then an email, the accuracy report on the fresh batch, and the bad-reads page with a fax's misreads beside their page crops."></p>

**[Open the review screen](https://isaiahbjork.github.io/rfq-match/)** (a run recorded with Claude, on sample data; no sign-in) · [Accuracy](https://isaiahbjork.github.io/rfq-match/#/accuracy) · [Bad reads](https://isaiahbjork.github.io/rfq-match/#/bad-reads)

- **Every field boxed on its page.** PDF forms, scanned PDFs (Tesseract, locally), spreadsheets, ERP CSV exports, emails and their attachments all become positioned words. Claude lists each line item with the line numbers it came from, and code finds every value among those words: a part number as whole words, exactly; a quantity in the table's quantity column when there is a table. A value the page does not contain is flagged, and the line waits for a person.
- **Matches you can check.** Part numbers are normalized (separators, maker prefixes, leading zeros, bearing seal suffixes, cross-reference numbers), candidates come from part-number keys and IDF-weighted description tokens, and Claude picks among the top five with a one-sentence reason, or says "no match" when the distributor doesn't stock it.
- **Accuracy measured on documents nothing was tuned on.** 80 RFQs were the development set. Then the code, prompts and calibration were frozen, 40 more RFQs were generated from a new seed, and the frozen pipeline ran on them once. Those 40 are the headline. Lines below the line go to a keyboard-driven review screen; decisions export to CSV and ERP-ready JSON.

The worked example is Harbor Line Supply, the industrial distributor from [handrail](https://github.com/isaiahbjork/handrail) (sample data; every company is invented and uses a reserved `.example` domain). It stocks 5,000 items: bearings, fasteners, o-rings, hydraulic and pneumatic fittings, belts, fuses, abrasives, safety gear. Eleven customers send requests for quotation the way customers do: PDF forms in three layouts, office scans and faxes, spreadsheets with the header on row 6, ERP exports full of their own item numbers, and emails ("could use six", "same brand as last order is fine", a quoted thread from last month). A fifth of the lines ask for something Harbor Line doesn't carry, usually one size, grade or finish away from something it does.

## Results

**The fresh batch: 40 RFQs, 323 lines, generated after the code froze and run once.** Each cell is **Claude** · rules baseline.

| Documents | RFQs | Lines | Field accuracy | Top-1 match | Auto-accepted | Correct when auto-accepted |
|---|---:|---:|---:|---:|---:|---:|
| PDF forms | 10 | 74 | 98.9% · 100.0% | 100.0% · 93.2% | 78.4% · 62.2% | 58/58 · 46/46 |
| Scanned PDFs | 10 | 98 | 96.7% · 84.7% | 95.9% · 64.3% | 55.1% · 23.5% | 54/54 · 23/23 |
| Spreadsheets and CSV | 10 | 105 | 100.0% · 100.0% | 100.0% · 82.9% | 64.8% · 45.7% | 68/68 · 48/48 |
| Emails | 10 | 46 | 99.1% · 74.8% | 97.8% · 63.0% | 65.2% · 39.1% | 30/30 · 17/18 |
| **All** | 40 | 323 | **98.6%** · 91.8% | **98.5%** · 76.8% | **65.0%** · 41.8% | **210/210** · 134/135 |

**These are sample documents, and the labels are generated.** Every RFQ and its labels come from [`sample/generate.py`](src/rfq_match/sample/generate.py): the label is the generator's ground truth for each line, not a person's reading. The fresh batch shares the generator's vocabulary and layouts with the first 80, so it tests this code on documents it has never seen, not on a new customer's wording. 210 of 210 right means at least 98.2% with 95% confidence (Wilson interval), not 100%.

- **Field accuracy**: part number, description, quantity, unit and need-by date against the labels, scored strictly. A description needs the same words in any order (token sort ratio 90) and exactly the same numbers, so `4-1/4" bore` for `1-1/4" bore` or GR5 for GR8 is wrong. A part number must match letter for letter, ignoring separators, or appear as whole words of a description the label keeps it in. A line the run never extracted counts as five wrong fields.
- **Top-1 match**: the SKU is one the label accepts (any maker's version when the customer named none), or the run said "no match" for a line Harbor Line doesn't stock. 63 of the 64 unstocked lines were correctly left unmatched.
- **Auto-accepted**: lines that went straight through with no person, and how many of those were right: the right item, quantity and unit. The need-by date also reaches the quote and is not part of this count; it was right on every line of the fresh batch.

What the Claude run got wrong on the fresh batch: 21 of 323 lines. Eight of them were auto-accepted, all with the right item, quantity and unit, so nothing wrong reached a quote.

- **Ten OCR misreads on scans**: five part numbers (`UCP2G5-16-SS` for `UCP205-16-SS`, `1p-206-20`, `BHS8.1210`, `CSHA-0420-0056`, `144-28` for `1/4-28`), four descriptions (`M12-1,75`, `110-1.5` for `M10-1.5`, `1Z0VAC`, a rod `412 FT` long for `12 FT`), and one quantity read as 40 for 10. Nine went to review. The tenth, `M12-1,75` for `M12-1.75`, was auto-accepted with the right nut. The 40-for-10 is the kind of error that reaches a quote; the second OCR read flagged it (the re-read cell said 10), though OCR's low confidence in the same line's description had already sent it to review.
- **Ten descriptions without the part number the label keeps in them** (the model wrote "Belt" with part number `B92`; the label has `B92` and "Belt B92"). The order is the same either way, so seven of these were auto-accepted and count as correct orders; the strict scorer still counts the description wrong.
- **One line matched to an item the label says isn't stocked**, sent to review.

The rules baseline's one wrong auto-accept was an M5 class 8 hex nut matched to a lock nut whose maker's number differs by one type letter (`NMH-M5-0.8-ZP` and `NML-M5-0.8-ZP` share a part-number stem), when the label says Harbor Line doesn't carry the hex nut. Nothing in the checks would catch that if Claude made the same pick.

**What the fresh batch found that the first 80 didn't.** Two date forms the grounding doesn't recognize: "We need these by Tue 12/08." (two-digit month and day, no year) and "All items required by 12/19/26" (a two-digit year inside a sentence cell). Claude read every date right, but code couldn't find them on the page, so 26 lines were flagged. For 19 of them it was the only reason they went to review: 6 directly, and 13 through the lower confidence an unfound value brings. That is the safe direction, and it is reviewer time. It is not fixed here: a fix written after seeing the fresh batch would need a third batch to be measured honestly.

**The first batch's test split** (40 RFQs, 331 lines): Claude 98.4% field accuracy, 99.4% top-1, 65.9% auto-accepted, 218/218 correct when auto-accepted; rules 89.9%, 74.0%, 37.2%, 123/123. These lean optimistic: the confidence model never saw these documents, but checks and two prompt rules were written while reading misses on all 80, test split included. The [accuracy page](https://isaiahbjork.github.io/rfq-match/#/accuracy) has both tables by document type and field.

**What each part buys**, top-1 match on the same documents:

| Extraction | Picker | Fresh batch | Test split |
|---|---|---:|---:|
| rules | rules (top candidate if unambiguous) | 76.8% | 74.0% |
| Claude Haiku 5.5 | rules | 85.1% | 84.0% |
| Claude Haiku 5.5 | Claude Sonnet 5.5 | **98.5%** | **99.4%** |

Reading the documents with Haiku ($0.10 for all 120) lifts top-1 by eight to ten points, mostly on emails and scans. The rest comes from the $1.63 of Sonnet choosing among candidates.

Claude here is `claude-haiku-5-5` reading the documents and `claude-sonnet-5-5` choosing among candidates. The recorded run covers all 120 RFQs: 240 calls, 729K input and 215K output tokens, **$1.73** ($1.17 for the first 80, $0.56 for the fresh 40). At that rate, 2,500 documents a month cost about $36 in model calls and about an hour and a half of run time with six documents in parallel; on documents like these, about two thirds of the lines would need no person. Every miss is on the [bad-reads page](https://isaiahbjork.github.io/rfq-match/#/bad-reads) with its page crop, the OCR text and the model's output.

## Quickstart

Python 3.12 and [uv](https://docs.astral.sh/uv/). No API key needed.

```sh
git clone https://github.com/isaiahbjork/rfq-match && cd rfq-match && uv sync
uv run rfq-match run --extractor claude --picker claude --name claude   # replays the recorded Claude run
uv run rfq-match eval --run claude                                     # the table above (--split test for the other)
```

`uv run rfq-match run` runs the rules baseline instead. `uv run rfq-match serve --run claude` opens the review screen on localhost with decisions saved to SQLite; `rfq-match export --run claude --format erp` writes the decided lines as JSON. `rfq-match read FILE` prints any document the way the extractor sees it.

Scans, and the second read of their quantities, come from the committed OCR cache, so Tesseract is only needed for new scanned documents (`brew install tesseract` or `apt-get install tesseract-ocr`).

## How it works

```mermaid
flowchart LR
  F["PDF · scan · xlsx · csv · eml + attachments"] --> I["ingest<br/>positioned words, OCR with deskew"]
  I --> X{"extract"}
  X -->|rules| R["header to columns,<br/>email patterns"]
  X -->|Claude Haiku 5.5| H["items + cited line ids"]
  R --> G["locate every value in its cited words:<br/>part numbers exact, qty in its column"]
  H --> G
  G --> C["candidates: part-number keys,<br/>IDF description tokens"]
  C --> P{"pick"}
  P -->|rules| PR["top candidate if unambiguous"]
  P -->|Claude Sonnet 5.5| PS["one of five, or none, with a reason"]
  PR --> D["checks: second OCR read, pack sizes,<br/>near-miss part numbers, unread rows;<br/>then calibrated confidence"]
  PS --> D
  D -->|clears every check| A["auto-accept"]
  D -->|anything else| V["review screen"]
  A --> E["CSV · ERP JSON"]
  V --> E
```

`src/rfq_match/` is about 4,000 lines, plus the review screen (1,000 lines of HTML, CSS and JavaScript with no build step) and the sample generator.

| Module | What it does |
|---|---|
| [`ingest/`](src/rfq_match/ingest) | Every input becomes one [`Document`](src/rfq_match/doc.py): pages of positioned words grouped into lines (points for PDFs, cells for sheets, characters for email). Scans are rendered at 300 dpi, straightened by projection profile, stripped of table rules and read by Tesseract, keeping each word's confidence. An email's PDF, xlsx and csv attachments become documents of their own, with the email as context. [`reread.py`](src/rfq_match/ingest/reread.py) reads a scanned quantity's cell twice more. |
| [`extract/`](src/rfq_match/extract) | The rules extractor, the Claude extractor (structured output: items with the line ids they came from) and [`locate.py`](src/rfq_match/extract/locate.py), which finds each value among the cited words or flags it: descriptions tolerate OCR noise, part numbers must match exactly (a near match keeps the printed text and goes to review), and a quantity must sit in the table's quantity column. |
| [`match/normalize.py`](src/rfq_match/match/normalize.py) | Part-number keys and canonical description tokens: "hex bolt", "HHCS" and "hex cap screw" are one thing; `1 1/2`, `1.5` and `1-1/2"` are one size; `-8` on a hydraulic line is 1/2; `3/8 tube x 1/4 NPT` keeps its order. |
| [`match/retrieve.py`](src/rfq_match/match/retrieve.py) | Top five candidates with their evidence: whole or stem part-number hit, how much of the line each covers, which sizes and which material or finish words it lacks. Every iteration is sorted, so candidates are identical on every machine. |
| [`match/pick.py`](src/rfq_match/match/pick.py) | The rules picker and the Claude picker (one call per document, reason written before the SKU). |
| [`match/confidence.py`](src/rfq_match/match/confidence.py) | An eleven-signal logistic model fit on the tune split, where "right" means item, quantity and unit, and the lowest threshold that keeps the tune split's accepted lines at least 99% right. |
| [`pipeline.py`](src/rfq_match/pipeline.py) | Runs a document end to end and decides: auto-accept or review, with the reasons. Converts the customer's unit to the catalog's (250 EA of a box of 100 is 3 BX), and lists rows that look like items but that no extracted line came from. |
| [`llm.py`](src/rfq_match/llm.py) | Claude calls recorded to tapes and replayed without a key; a replay whose request differs stops and says what changed. Each call's worst-case cost is reserved against the cap before it is sent, so parallel calls cannot overshoot it. |
| [`report.py`](src/rfq_match/report.py), [`evaluate.py`](src/rfq_match/evaluate.py) | Alignment of extracted lines to labeled ones, the accuracy table, and every miss for the bad-reads page. |
| [`server.py`](src/rfq_match/server.py), [`store.py`](src/rfq_match/store.py), [`exporter.py`](src/rfq_match/exporter.py), [`review/`](src/rfq_match/review) | The review screen (FastAPI locally, static on Pages), decisions in SQLite with an append-only log, lines a reviewer adds, CSV and ERP JSON exports. |

## Why it's built this way

**One shape for every input.** A fax, a spreadsheet cell and an email line are all positioned words. Extraction, grounding, review highlighting and the exports' source boxes work the same way on all of them, and adding a format means writing one reader.

**The model cites; code checks.** Claude returns each item with the ids of the lines it came from, and nothing else about position. Code then looks for every value among those lines' words. Descriptions may differ by OCR noise. A part number must be on the page exactly, as whole words; one the model corrected ("6910-2Z" where the page reads "6910-22") or shortened ("6205" where it reads "6205-2RS") goes to a person with the printed text beside it. When the document has a table, a quantity must be a whole word in its quantity column, so a line number or a size that happens to equal it doesn't count. In an email there is no column: a number next to a unit word is preferred, but any equal number on the cited line grounds the quantity, a list number such as "3." included. That gives every field a box on the page without asking a model for coordinates, and it turns "the model made up a quantity" into a flag instead of an order.

**Retrieval in code, judgment in the model.** Normalizing part numbers and ranking 5,000 items is deterministic and testable, so it is code. Deciding whether "1/2 x 4-1/2 hex head cap screw grade 5 zinc" means the coarse-thread item, or whether an Ostrava 6202-2Z is the same part as a Tamsen TB6202-ZZ, is judgment, so Claude makes it, from five candidates, and writes down the deciding detail before it names the SKU. Writing the reason first fixed a class of misses where the reason said "not offered" and the SKU field said otherwise.

**Checks a model can't argue with.** A line goes to a person if any value isn't in its source, if OCR was unsure of a value (confidence under 60), if a second and third read of a scanned quantity both disagree with the first, if the model corrected a part number, if the pick isn't retrieval's first choice, if the item lacks a size or a material, grade or finish word the customer wrote, if the written part number is a near miss of the item's (`600322` beside `6003ZZ`), if the unit doesn't convert, if the pack is far bigger than the quantity asked, or if a box quantity equals the pack size written on the line ("100 x gloves, box of 100"). The calibrated confidence comes last. On the fresh batch it held back no line on its own: every line below the threshold had also failed a check. The checks are the gate; the confidence model matters more for the rules run.

**A missed line is visible.** A model that skips a row leaves nothing to review, so every document is also read by the rules extractor, and any row it takes for an item that no extracted line came from is listed on the document and in the ERP file as possibly missed. A reviewer can add the line by hand; it is exported like any decided line, and every decision lands in an append-only log.

**Recorded runs replay exactly.** The tapes hold each request and the model's output, never headers or keys. A replay recomputes everything and checks each request against the recording byte for byte, so CI catches any code change that alters what the models see, and scores the run. `rfq-match record` re-records only the calls whose request changed.

## Accuracy, honestly

- The sample documents, their wording and the synonym tables were written by the same person, so the tables cover this sample's vocabulary by construction. With perfect extraction, retrieval puts a correct item first on all 540 stocked lines of the first batch; that says the tables are complete for this sample, not for your customers. Label a few weeks of your own RFQs before trusting a number.
- The first 80 documents were read closely while building. All sixteen fixes in [tests/regressions.json](tests/regressions.json) came from misses on them, test split included, and two prompt rules (bearing suffixes, o-ring durometer) were written from them. That is why the headline is the fresh batch, which nothing was tuned on. The second OCR read, for example, was designed on the first batch's 400-for-100 misread, where it was the only check that fired. On the fresh batch it flagged a 40-for-10 it had never seen and raised two false alarms, and it changed no decision: all three lines had other flags.
- The strict scorer counts a part number pulled out of a description as a wrong description even when the order is right. A looser scorer (any subset of the label's words) gave 99.0% field accuracy on the test split instead of 98.4%; it also passed `4-1/4" bore` for `1-1/4" bore`, which is why it went.
- Labels follow distributor conventions that are stated in the picker's prompt: an unstated material is plain steel, an unstated bearing seal is open, a thread without a pitch is coarse, a maker's prefix names that maker. A shop with other conventions needs other labels and other rules.
- 323 lines is enough to see the difference between Claude and rules (98.5% against 76.8% top-1), not to tell 98.5% from 97.5%.

## Live runs and recordings

Put `ANTHROPIC_API_KEY` in `.env` (see [`.env.example`](.env.example)).

```sh
uv run rfq-match run --extractor claude --picker claude --mode live    # a live run, nothing recorded
uv run rfq-match record                                                # all 120 RFQs; tapes in recordings/
uv run rfq-match tune --run claude                                     # refit confidence on the tune split
uv run rfq-match eval --run claude
```

A full recording is 120 Haiku calls ($0.10) and 120 Sonnet calls ($1.63), about four minutes with six documents in parallel; `record` keeps every tape whose request is unchanged, so adding documents pays only for the new ones. `RFQ_MATCH_MAX_USD` (default $10) caps what a run spends. `RFQ_MATCH_EXTRACT_MODEL` and `RFQ_MATCH_PICK_MODEL` change the models; the calibration is per pair of models, so `tune` again after changing either.

## Your own documents and catalog

```sh
uv run rfq-match run --extractor claude --picker claude --mode live --docs ~/rfqs --name mine
uv run rfq-match serve --run mine
```

The catalog is a CSV with `sku, mfr, mfr_pn, description, uom` (and optionally `pack_qty, category, alt_pns`); point `RFQ_MATCH_SAMPLE` at a folder holding yours. The shipped calibration was fit on the sample; for your own numbers, label your documents in the same `labels.json` shape ([data/sample/labels.json](data/sample/labels.json)), split them into tune and test, and run `tune` and `eval`. Synonyms and maker conventions live in [`normalize.py`](src/rfq_match/match/normalize.py).

## Limits

- The sample is 120 documents generated from one catalog, with generated labels. There are no real customer documents in this repo. Real RFQs bring layouts, abbreviations and handwriting this sample doesn't have.
- OCR is Tesseract. It reads clean office scans well and faxes poorly; there is no handwriting support, and cloud OCR (Azure, Textract) is not wired in. A scanned page that Tesseract mangles shows up as review flags, not as silent errors, but it still costs a person's time.
- The extraction schema takes whole-number quantities and six units (EA, BX, PK, FT, RL, PR). 12.5 FT, dozens, cases and gallons are outside it today; the model maps what it can, and grounding flags the rest.
- Need-by dates written as `12/08` with no year, or with a two-digit year inside a sentence, are not recognized on the page (see Results): those lines go to review.
- Email attachments are read when they are PDF, xlsx or csv, and are covered by tests but not measured: no sample email has one. An email body that restates its attachment's items is extracted twice. Word files, images and zip files are not read. HTML email is reduced to text.
- Part-number keys can match across product types when two makers' numbers differ by a type letter in the stem (see Results).
- One catalog, read from CSV. There is no ERP connector; the JSON export is shaped for import (SKU, quantity in the selling unit, need-by date, the source box).
- The local review screen has no accounts: decisions carry the name the reviewer types, and the server binds to localhost. On the static site, decisions stay in your browser.
- No embeddings. Candidates come from part-number keys and description tokens; a catalog described in very different words from its customers needs synonyms or an embedding stage.

## Layout

```
src/rfq_match/          ingest, extract, match, pipeline, report, server, CLI
src/rfq_match/review/   the review screen (static HTML, CSS and JavaScript)
src/rfq_match/sample/   the generator for the catalog and the 120 labeled RFQs
data/sample/            catalog.csv, labels.json, the RFQ files and their OCR cache (with second reads)
recordings/             the recorded Claude run, one tape per document and step
calibration/            the fitted confidence models
tests/                  unit tests, a regression test per fixed miss, both runs end to end on all three splits
```

The code is MIT licensed. The Bjork Grotesk font files in `src/rfq_match/review/fonts/` are under their own license: [LICENSE-BJORK-GROTESK.md](src/rfq_match/review/fonts/LICENSE-BJORK-GROTESK.md). Built by [Isaiah Bjorklund](https://isaiahbjork.com).
