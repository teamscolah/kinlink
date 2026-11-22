from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol

import pandas as pd
import splink.comparison_level_library as cll
import splink.comparison_library as cl

from kinlink.config import ConfigError, FieldSpec

if TYPE_CHECKING:
    from splink.internals.comparison_level_creator import ComparisonLevelCreator


class Strength(Enum):
    IDENTIFIER = "identifier"
    STRONG = "strong"
    MEDIUM = "medium"
    COARSE = "coarse"


@dataclass(frozen=True)
class BlockingKey:
    column: str
    strength: Strength
    array_column: str | None = None
    finer: str | None = None


@dataclass(frozen=True)
class Comparison:
    splink: cl.CustomComparison
    labels: tuple[str, ...]
    levels: tuple[ComparisonLevelCreator, ...] = ()
    name: str = ""
    codes: tuple[str, ...] = ()

    def label(self, gamma: int) -> str:
        return "missing" if gamma < 0 else self.labels[gamma]

    def exact_only(self) -> Comparison:
        null, strongest, otherwise = self.levels[0], self.levels[1], self.levels[-1]
        return Comparison(
            cl.CustomComparison([null, strongest, otherwise], output_column_name=self.name),
            ("different", self.labels[-1]),
            (null, strongest, otherwise),
            self.name,
            (f"{self.codes[-1].split('.')[0]}.different", self.codes[-1]),
        )


class FieldType(Protocol):
    name: str
    source_columns: tuple[str, ...]

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame: ...

    def comparison(self) -> Comparison: ...

    def blocking_keys(self) -> list[BlockingKey]: ...


def build_comparison(
    name: str,
    kind: str,
    null_column: str,
    levels: list[tuple[ComparisonLevelCreator, str, str]],
    otherwise: tuple[str, str] = ("different", "different"),
) -> Comparison:
    """Levels run strongest first, each with a label in words and a code stable across releases."""
    creators = [cll.NullLevel(null_column), *(level for level, _, _ in levels), cll.ElseLevel()]
    labels = (otherwise[0], *(label for _, label, _ in reversed(levels)))
    codes = tuple(f"{kind}.{code}" for code in (otherwise[1], *(c for _, _, c in reversed(levels))))
    return Comparison(
        cl.CustomComparison(creators, output_column_name=name), labels, tuple(creators), name, codes
    )


def joined_text(records: pd.DataFrame, columns: tuple[str, ...]) -> pd.Series:
    parts = records[list(columns)].fillna("").astype(str)
    return parts.agg(" ".join, axis=1).str.strip()


def single_column(spec: FieldSpec) -> str:
    if len(spec.columns) != 1:
        raise ConfigError(f"field '{spec.name}' ({spec.type}) reads exactly one column")
    return spec.columns[0]


def take_options(spec: FieldSpec, allowed: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(spec.options) - set(allowed))
    if unknown:
        raise ConfigError(f"field '{spec.name}' has unknown options: {', '.join(unknown)}")
    return {key: spec.options.get(key, default) for key, default in allowed.items()}


def empty_to_none(series: pd.Series) -> pd.Series:
    return series.where(series.astype(bool), None)
