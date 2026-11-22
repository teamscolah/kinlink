from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import combinations

import pandas as pd

from kinlink.fields.birth_date import DEFAULT_FORMATS, parse_date
from kinlink.store import ordered
from kinlink.workspace import Workspace


@dataclass(frozen=True)
class Score:
    method: str
    flagged: int
    correct: int
    true_pairs: int

    @property
    def precision(self) -> float:
        return self.correct / self.flagged if self.flagged else 0.0

    @property
    def recall(self) -> float:
        return self.correct / self.true_pairs if self.true_pairs else 0.0

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0


def evaluate(workspace: Workspace, truth_column: str) -> list[Score]:
    name_columns = _columns_of(workspace, "person_name")
    date_specs = [spec for spec in workspace.project.fields if spec.type == "birth_date"][:1]
    date_columns = [spec.columns[0] for spec in date_specs]
    columns = list(dict.fromkeys([workspace.id_column, truth_column, *name_columns, *date_columns]))
    records = workspace.source.read(columns).records.astype({workspace.id_column: str})
    truth = _pairs_within(records, [truth_column], workspace.id_column)
    scored = workspace.store.scored_pairs()
    thresholds = workspace.project.thresholds
    scores = []
    if name_columns and date_specs:
        formats = tuple(date_specs[0].options.get("formats", DEFAULT_FORMATS))
        keys = _exact_keys(records, workspace.id_column, name_columns, date_columns[0], formats)
        scores.append(
            _score(
                "Exact match on cleaned name and date of birth",
                _pairs_within(keys, ["key"], workspace.id_column),
                truth,
            )
        )
    for label, threshold in [
        (f"Kinlink, auto-match (≥ {thresholds.auto_match})", thresholds.auto_match),
        (f"Kinlink, auto-match + review (≥ {thresholds.review})", thresholds.review),
    ]:
        flagged = scored[scored["probability"] >= threshold]
        scores.append(_score(label, set(zip(flagged["id_l"], flagged["id_r"], strict=True)), truth))
    return scores


def _score(method: str, flagged: set[tuple[str, str]], truth: set[tuple[str, str]]) -> Score:
    return Score(method, len(flagged), len(flagged & truth), len(truth))


def _columns_of(workspace: Workspace, field_type: str) -> list[str]:
    return [c for spec in workspace.project.fields if spec.type == field_type for c in spec.columns]


def _exact_keys(
    records: pd.DataFrame,
    id_column: str,
    name_columns: list[str],
    date_column: str,
    formats: tuple[str, ...],
) -> pd.DataFrame:
    words = records[name_columns].map(lambda v: v.lower().split() if isinstance(v, str) else [])
    names = words.agg(lambda row: " ".join(sorted(w for part in row for w in part)), axis=1)
    dates = records[date_column].map(lambda v: parse_date(v, formats, date.today()))
    keys = pd.DataFrame({id_column: records[id_column], "key": names + "|" + dates.astype(str)})
    return keys[(names != "") & dates.notna()]


def _pairs_within(records: pd.DataFrame, keys: list[str], id_column: str) -> set[tuple[str, str]]:
    pairs = set()
    for _, group in records.groupby(keys, dropna=True):
        pairs.update(ordered(a, b) for a, b in combinations(group[id_column].astype(str), 2))
    return pairs
