"""Spreadsheets and CSV exports: one word per non-empty cell, positioned by column and row."""

from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from ..doc import Document, Page, TextLine, Word


def _cell_text(v: object) -> str:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _grid(rows: list[list[object]], doc_id: str, path: Path, kind: str) -> Document:
    lines: list[TextLine] = []
    width = 1
    for r, row in enumerate(rows):
        words = [
            Word(text=_cell_text(v), x0=c, y0=r, x1=c + 1, y1=r + 1)
            for c, v in enumerate(row)
            if v is not None and _cell_text(v) != ""
        ]
        if words:
            lines.append(TextLine(id=len(lines), page=1, words=words))
            width = max(width, len(row))
    page = Page(number=1, width=width, height=max(len(rows), 1), units="cell")
    return Document(id=doc_id, path=str(path), kind=kind, pages=[page], lines=lines)  # type: ignore[arg-type]


def read_xlsx(path: Path, doc_id: str) -> Document:
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return _grid(rows, doc_id, path, "xlsx")


def read_csv(path: Path, doc_id: str) -> Document:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t|") if text.strip() else csv.excel
    rows: list[list[object]] = [list(r) for r in csv.reader(text.splitlines(), dialect)]
    return _grid(rows, doc_id, path, "csv")
