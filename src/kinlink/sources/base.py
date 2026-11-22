from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd

FILE_COLUMN = "_file"


class SourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class SourceData:
    records: pd.DataFrame
    problems: list[str] = field(default_factory=list)


class Source(Protocol):
    def read(self, columns: list[str]) -> SourceData: ...


def select_columns(frame: pd.DataFrame, columns: list[str], where: str) -> pd.DataFrame:
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise SourceError(f"{where} has no column(s): {', '.join(missing)}")
    extra = [FILE_COLUMN] if FILE_COLUMN in frame.columns else []
    return frame[columns + extra]


def as_text(value: object) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    return text or None
