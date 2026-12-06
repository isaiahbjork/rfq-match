#!/usr/bin/env sh
# Both runs on the 120 sample RFQs, from the committed recording and OCR cache: no key, no Tesseract.
set -eu
uv run rfq-match run --extractor claude --picker claude --name claude
uv run rfq-match run
uv run rfq-match eval --run claude --split fresh
uv run rfq-match eval --run rules --split fresh
