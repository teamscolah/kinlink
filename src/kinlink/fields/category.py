from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd
import splink.comparison_level_library as cll

from kinlink.config import FieldSpec
from kinlink.fields.base import (
    BlockingKey,
    Comparison,
    Strength,
    build_comparison,
    single_column,
    take_options,
)


def normalise_category(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return re.sub(r"[\s\-_]+", " ", value).strip().lower() or None


@dataclass(frozen=True)
class Category:
    name: str
    column: str

    @classmethod
    def from_spec(cls, spec: FieldSpec) -> Category:
        take_options(spec, {})
        return cls(spec.name, single_column(spec))

    @property
    def source_columns(self) -> tuple[str, ...]:
        return (self.column,)

    @property
    def _value(self) -> str:
        return f"{self.name}__value"

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {self._value: records[self.column].map(normalise_category)}, index=records.index
        )

    def comparison(self) -> Comparison:
        return build_comparison(
            self.name,
            "category",
            self._value,
            [(cll.ExactMatchLevel(self._value, term_frequency_adjustments=True), "same", "same")],
        )

    def blocking_keys(self) -> list[BlockingKey]:
        return [BlockingKey(self._value, Strength.COARSE)]
