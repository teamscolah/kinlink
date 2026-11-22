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


@dataclass(frozen=True)
class Comparison:
    splink: cl.CustomComparison
    labels: tuple[str, ...]

    def label(self, gamma: int) -> str:
        return "missing" if gamma < 0 else self.labels[gamma]


class FieldType(Protocol):
    name: str
    source_columns: tuple[str, ...]

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame: ...

    def comparison(self) -> Comparison: ...

    def blocking_keys(self) -> list[BlockingKey]: ...


def build_comparison(
    name: str,
    null_column: str,
    levels: list[tuple[ComparisonLevelCreator, str]],
    else_label: str = "different",
) -> Comparison:
    creators = [cll.NullLevel(null_column), *(level for level, _ in levels), cll.ElseLevel()]
    labels = (else_label, *(label for _, label in reversed(levels)))
    return Comparison(cl.CustomComparison(creators, output_column_name=name), labels)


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
