from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd
import splink.comparison_level_library as cll

from kinlink.config import ConfigError, FieldSpec
from kinlink.fields.base import (
    BlockingKey,
    Comparison,
    Strength,
    build_comparison,
    single_column,
    take_options,
)


@dataclass(frozen=True)
class Identifier:
    name: str
    column: str
    pattern: re.Pattern[str] | None

    @classmethod
    def from_spec(cls, spec: FieldSpec) -> Identifier:
        raw_pattern = take_options(spec, {"pattern": None})["pattern"]
        try:
            pattern = re.compile(raw_pattern) if raw_pattern else None
        except re.error as error:
            raise ConfigError(f"field '{spec.name}': invalid pattern: {error}") from error
        return cls(spec.name, single_column(spec), pattern)

    @property
    def source_columns(self) -> tuple[str, ...]:
        return (self.column,)

    @property
    def _value(self) -> str:
        return f"{self.name}__value"

    def normalise(self, value: object) -> str | None:
        if not isinstance(value, str) or not value.strip():
            return None
        cleaned = value.strip().upper()
        if self.pattern and not self.pattern.fullmatch(cleaned):
            return None
        return re.sub(r"[^0-9A-Z]", "", cleaned) or None

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {self._value: records[self.column].map(self.normalise)}, index=records.index
        )

    def comparison(self) -> Comparison:
        return build_comparison(
            self.name,
            "identifier",
            self._value,
            [
                (cll.ExactMatchLevel(self._value), "same", "same"),
                (cll.LevenshteinLevel(self._value, 1), "one character apart", "one_char_apart"),
            ],
        )

    def blocking_keys(self) -> list[BlockingKey]:
        return [BlockingKey(self._value, Strength.IDENTIFIER)]
