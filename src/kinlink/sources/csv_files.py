from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

_ENCODINGS = ("utf-8-sig", "cp1252")
_DELIMITERS = ",;\t|"


@dataclass(frozen=True)
class CsvFile:
    records: pd.DataFrame
    encoding: str
    delimiter: str
    problems: list[str] = field(default_factory=list)

    @property
    def headers(self) -> list[str]:
        return list(self.records.columns)


def read_csv_file(path: Path) -> CsvFile:
    text, encoding = _decode(path.read_bytes())
    delimiter = _sniff_delimiter(text)
    rows = csv.reader(io.StringIO(text), delimiter=delimiter)
    headers = [header.strip() for header in next(rows, [])]
    if not any(headers):
        return CsvFile(pd.DataFrame(), encoding, delimiter, [f"{path.name}: no header row"])
    records, problems = [], []
    for line_number, row in enumerate(rows, start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(headers):
            problems.append(
                f"{path.name} line {line_number}: {len(row)} values, expected {len(headers)}"
            )
            continue
        records.append([cell.strip() or None for cell in row])
    return CsvFile(
        pd.DataFrame(records, columns=headers, dtype=object), encoding, delimiter, problems
    )


def _decode(data: bytes) -> tuple[str, str]:
    for encoding in _ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def _sniff_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:20])
    try:
        return csv.Sniffer().sniff(sample, delimiters=_DELIMITERS).delimiter
    except csv.Error:
        return ","
