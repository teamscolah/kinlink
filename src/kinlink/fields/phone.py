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

_SCIENTIFIC = re.compile(r"\d[.,]\d*e\+?\d+", re.IGNORECASE)


def to_e164(value: object, country_code: str) -> str | None:
    if not isinstance(value, str) or _SCIENTIFIC.search(value):
        return None
    digits = re.sub(r"\D", "", value).removeprefix("00")
    if digits.startswith(country_code):
        national = digits[len(country_code) :]
    else:
        national = digits.removeprefix("0")
    national = national.removeprefix("0")
    return f"+{country_code}{national}" if len(national) >= 7 else None


@dataclass(frozen=True)
class Phone:
    name: str
    column: str
    country_code: str

    @classmethod
    def from_spec(cls, spec: FieldSpec) -> Phone:
        country_code = str(take_options(spec, {"country_code": None})["country_code"] or "")
        if not country_code.isdigit():
            raise ConfigError(f"field '{spec.name}' needs a numeric country_code, e.g. \"233\"")
        return cls(spec.name, single_column(spec), country_code)

    @property
    def source_columns(self) -> tuple[str, ...]:
        return (self.column,)

    @property
    def _number(self) -> str:
        return f"{self.name}__e164"

    @property
    def _last7(self) -> str:
        return f"{self.name}__last7"

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame:
        numbers = records[self.column].map(lambda v: to_e164(v, self.country_code))
        return pd.DataFrame(
            {
                self._number: numbers,
                self._last7: numbers.map(lambda n: n[-7:] if isinstance(n, str) else None),
            },
            index=records.index,
        )

    def comparison(self) -> Comparison:
        return build_comparison(
            self.name,
            "phone",
            self._number,
            [
                (
                    cll.ExactMatchLevel(self._number, term_frequency_adjustments=True),
                    "same number",
                    "same_number",
                ),
                (cll.ExactMatchLevel(self._last7), "same last 7 digits", "same_last7"),
            ],
        )

    def blocking_keys(self) -> list[BlockingKey]:
        return [BlockingKey(self._last7, Strength.STRONG)]
