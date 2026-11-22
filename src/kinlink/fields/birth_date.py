from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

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

DEFAULT_FORMATS = ("%d/%m/%Y", "%Y-%m-%d")
_PLACEHOLDER_DAYS = {(1, 1), (12, 31)}


def parse_date(value: object, formats: tuple[str, ...], today: date) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    for date_format in formats:
        try:
            parsed = datetime.strptime(value.strip(), date_format).date()
        except ValueError:
            continue
        if parsed > today:
            parsed = parsed.replace(year=parsed.year - 100)
        return parsed
    return None


def parse_age(value: object) -> int | None:
    try:
        age = int(float(str(value).strip()))
    except ValueError:
        return None
    return age if 0 <= age <= 120 else None


@dataclass(frozen=True)
class BirthDate:
    needs_population = True
    name: str
    date_column: str
    age_column: str | None
    formats: tuple[str, ...]
    detect_placeholders: bool
    today: date

    @classmethod
    def from_spec(cls, spec: FieldSpec, today: date | None = None) -> BirthDate:
        options = take_options(
            spec, {"formats": list(DEFAULT_FORMATS), "placeholders": "auto", "age_column": None}
        )
        if options["placeholders"] not in ("auto", "none"):
            raise ConfigError(f"field '{spec.name}': placeholders must be 'auto' or 'none'")
        return cls(
            spec.name,
            single_column(spec),
            options["age_column"],
            tuple(options["formats"]),
            options["placeholders"] == "auto",
            today or date.today(),
        )

    @property
    def source_columns(self) -> tuple[str, ...]:
        return (
            (self.date_column,) if self.age_column is None else (self.date_column, self.age_column)
        )

    @property
    def _date(self) -> str:
        return f"{self.name}__date"

    @property
    def _year(self) -> str:
        return f"{self.name}__year"

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame:
        dates = records[self.date_column].map(lambda v: parse_date(v, self.formats, self.today))
        years = dates.map(lambda d: d.year if isinstance(d, date) else None).astype("Int64")
        if self.detect_placeholders:
            dates = dates.where(~self._placeholders(dates), None)
        if self.age_column is not None:
            ages = records[self.age_column].map(parse_age).astype("Int64")
            years = years.fillna(self.today.year - ages)
        return pd.DataFrame(
            {
                self._date: dates.map(lambda d: d.isoformat() if isinstance(d, date) else None),
                self._year: years,
            },
            index=records.index,
        )

    @staticmethod
    def _placeholders(dates: pd.Series) -> pd.Series:
        counts = dates.value_counts()
        overused = set(counts[counts >= max(10, len(dates) // 1000)].index)
        return dates.map(
            lambda d: (
                isinstance(d, date) and ((d.month, d.day) in _PLACEHOLDER_DAYS or d in overused)
            )
        )

    def comparison(self) -> Comparison:
        def year_gap(limit: int) -> cll.CustomLevel:
            return cll.CustomLevel(f"abs({self._year}_l - {self._year}_r) <= {limit}")

        return build_comparison(
            self.name,
            "birth_date",
            self._year,
            [
                (cll.ExactMatchLevel(self._date), "same date", "same_date"),
                (cll.ExactMatchLevel(self._year), "same year", "same_year"),
                (year_gap(1), "within a year", "within_1_year"),
                (year_gap(2), "within two years", "within_2_years"),
                (year_gap(10), "3 to 10 years apart", "within_10_years"),
            ],
            otherwise=("more than 10 years apart", "more_than_10_years"),
        )

    def blocking_keys(self) -> list[BlockingKey]:
        return [BlockingKey(self._year, Strength.COARSE, finer=self._date)]
