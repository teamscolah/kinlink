"""Link a population in parts that fit a memory limit, with the same pairs as one run.

The model learns once, from a sample, and then scores each part and each pair of parts with
Splink's `predict_within` and `predict_between`. Term frequencies come from the whole
population, so every pair gets the probability one big run would give it. Records marked
existing are only compared with new ones.
"""

from __future__ import annotations

import itertools
import logging
import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pandas as pd
from splink import DuckDBAPI, Linker, SettingsCreator

from kinlink.config import Thresholds
from kinlink.fields import FieldType, Strength
from kinlink.linking import (
    UNIQUE_ID,
    BlockingPlan,
    blocking_plans,
    explain,
    strongest_level_weights,
    tighten,
    train,
)

if TYPE_CHECKING:
    from splink.internals.splink_dataframe import SplinkDataFrame

SAMPLE_SIZE = 200_000
# Standardising names makes many short-lived Python objects; 1M rows at once peaked at 1.5 GB.
CHUNK_SIZE = 50_000
# A blocking rule may make this many candidate pairs per record (at least RULE_BUDGET_FLOOR)
# before it is narrowed: enough for name + birth year at 100,000 records, not at 1,000,000.
PAIRS_PER_RECORD = 100
RULE_BUDGET_FLOOR = 10_000_000
# With DuckDB at 600 MB these sizes kept 1,000,000 records under 1.1 GB in a 1.5 GB container.
PAIRS_PER_MB = 10_000
RECORDS_PER_MB = 250
_UNITS = {"kb": 1 / 1024, "kib": 1 / 1024, "mb": 1, "mib": 1, "gb": 1024, "gib": 1024}


@dataclass
class PartedLink:
    weights: dict[str, float]
    problems: list[str]
    runs: list[tuple[str, ...]]
    _score: Callable[[tuple[str, ...]], pd.DataFrame] = field(repr=False)
    _notify: Callable[..., None] = field(repr=False)
    _close: Callable[[], None] = field(repr=False)

    def pairs(self) -> Iterator[pd.DataFrame]:
        try:
            for number, run in enumerate(self.runs, start=1):
                self._notify("comparing", part=number, of=len(self.runs))
                yield self._score(run)
        finally:
            self._close()


def limits_for(memory_mb: float | None) -> tuple[int | None, int | None]:
    if memory_mb is None:
        return None, None
    return int(memory_mb * PAIRS_PER_MB), int(memory_mb * RECORDS_PER_MB)


def parse_memory(text: str | None) -> float | None:
    if text is None:
        return None
    match = re.fullmatch(r"\s*([\d.]+)\s*([a-zA-Z]+)\s*", text)
    if not match or match.group(2).lower() not in _UNITS:
        raise ValueError(f"memory limit {text!r} should look like 800MB or 2GB")
    return float(match.group(1)) * _UNITS[match.group(2).lower()]


def link_in_parts(
    fields: list[FieldType],
    records: pd.DataFrame,
    id_column: str,
    thresholds: Thresholds,
    *,
    work_dir: Path,
    existing: frozenset[str] = frozenset(),
    duckdb_config: dict[str, str] | None = None,
    on_event: Callable[..., None] | None = None,
    pairs_per_part: int | None = None,
    records_per_part: int | None = None,
    sample_size: int = SAMPLE_SIZE,
    chunk_size: int = CHUNK_SIZE,
    seed: int = 7,
) -> PartedLink:
    notify = on_event or (lambda *_args, **_values: None)
    con = duckdb.connect(str(work_dir / "kinlink.duckdb"), config=duckdb_config or {})
    columns = load_records(con, fields, records, id_column, chunk_size)
    coarse = [k.column for f in fields for k in f.blocking_keys() if k.strength is Strength.COARSE]
    plans = blocking_plans(fields, {column: _commonest_share(con, column) for column in coarse})
    con.register("incoming", pd.DataFrame({"id": sorted(existing)}, dtype=str))
    con.execute("CREATE TABLE existing_ids AS SELECT id FROM incoming")
    con.unregister("incoming")

    total = _scalar(con, "SELECT count(*) FROM records")
    plans, problems = tighten(
        plans,
        lambda plan: _candidate_pairs(con, plan, "records"),
        budget=max(RULE_BUDGET_FLOOR, PAIRS_PER_RECORD * total),
    )
    if not plans:
        raise ValueError("the fields give no way to find candidate pairs; add a name, phone or id")

    comparisons = {record_field.name: record_field.comparison() for record_field in fields}
    settings = SettingsCreator(
        link_type="dedupe_only",
        comparisons=[comparison.splink for comparison in comparisons.values()],
        blocking_rules_to_generate_predictions=[plan.rule() for plan in plans],
        retain_matching_columns=True,
        retain_intermediate_calculation_columns=True,
    )
    db = DuckDBAPI(connection=con)
    training_table = "records"
    if total > sample_size:
        con.execute(
            f"CREATE TABLE sample AS SELECT * FROM records ORDER BY hash({UNIQUE_ID}) "
            f"LIMIT {int(sample_size)}"
        )
        training_table = "sample"
    trainer = Linker(db.register(training_table), settings, log_level=logging.ERROR)
    notify("learning")
    problems += train(
        trainer,
        plans,
        set(comparisons),
        seed,
        lambda plan: _candidate_pairs(con, plan, training_table),
    )
    model = trainer.misc.save_model_to_json()
    weights = strongest_level_weights(model)
    notify("learned", weights=weights)

    linker = Linker(db.register("records"), model, log_level=logging.ERROR)
    for column in _term_frequency_columns(model):
        linker.table_management.compute_tf_table(column)

    pair_total = sum(_candidate_pairs(con, plan, "records") for plan in plans)
    parts = _part_count(total, pair_total, pairs_per_part, records_per_part)
    size = math.ceil(total / parts)
    new = _split(con, "new", "NOT", size, columns)
    old = _split(con, "old", "", size, columns)
    runs: list[tuple[str, ...]] = []
    for i, part in enumerate(new):
        runs.append((part,))
        runs += [(part, other) for other in new[i + 1 :]]
        runs += [(part, other) for other in old]

    registrations = itertools.count()

    def score(run: tuple[str, ...]) -> pd.DataFrame:
        # Splink wants a new name each time a table is registered, even the same table.
        tables = [db.register(name, table_name=f"{name}_{next(registrations)}") for name in run]
        predicted = _predict(linker, tables, thresholds.review)
        frame = predicted.as_pandas_dataframe()
        predicted.drop_table_from_database_and_remove_from_cache()
        return explain(frame, comparisons)

    return PartedLink(weights, problems, runs, score, notify, con.close)


def clusters(record_ids: list[str], pairs: pd.DataFrame) -> pd.DataFrame:
    """Group records joined by any pair; a group is named by its smallest id, as Splink does."""
    parent = {record_id: record_id for record_id in record_ids}

    def root(record_id: str) -> str:
        while parent[record_id] != record_id:
            parent[record_id] = parent[parent[record_id]]
            record_id = parent[record_id]
        return record_id

    for a, b in zip(pairs["id_l"].astype(str), pairs["id_r"].astype(str), strict=True):
        first, second = sorted((root(a), root(b)))
        parent[second] = first
    return pd.DataFrame(
        {"record_id": list(parent), "cluster_id": [root(record_id) for record_id in parent]}
    )


def load_records(
    con: duckdb.DuckDBPyConnection,
    fields: list[FieldType],
    records: pd.DataFrame,
    id_column: str,
    chunk_size: int = CHUNK_SIZE,
) -> list[str]:
    """Standardise into the `records` table a chunk at a time; returns its columns.

    A field that looks at every record while standardising (a birth date used suspiciously
    often is a placeholder) sets `needs_population = True` and is standardised in one go.
    """
    whole = {f.name: f.standardise(records) for f in fields if _needs_population(f)}
    columns: list[str] = []
    for start in range(0, len(records), chunk_size):
        chunk = records.iloc[start : start + chunk_size]
        parts = [
            whole[f.name].iloc[start : start + chunk_size]
            if f.name in whole
            else f.standardise(chunk)
            for f in fields
        ]
        frame = pd.concat(
            [chunk[[id_column]].astype(str).rename(columns={id_column: UNIQUE_ID}), *parts],
            axis=1,
        )
        con.register("incoming", frame)
        if not columns:
            con.execute("CREATE TABLE records AS SELECT * FROM incoming")
            columns = list(frame.columns)
        else:
            con.execute("INSERT INTO records SELECT * FROM incoming")
        con.unregister("incoming")
    return columns


def _needs_population(record_field: FieldType) -> bool:
    return getattr(record_field, "needs_population", False)


def _commonest_share(con: duckdb.DuckDBPyConnection, column: str) -> float:
    shares = con.execute(
        f'SELECT count(*) / sum(count(*)) OVER () FROM records WHERE "{column}" IS NOT NULL '
        f'GROUP BY "{column}" ORDER BY 1 DESC LIMIT 1'
    ).fetchall()
    return float(shares[0][0]) if shares else 1.0


def _predict(linker: Linker, tables: list[SplinkDataFrame], review: float) -> SplinkDataFrame:
    if len(tables) == 1:
        return linker.inference.predict_within(tables[0], threshold_match_probability=review)
    return linker.inference.predict_between(
        tables[0], tables[1], threshold_match_probability=review
    )


def _part_count(
    records: int, pairs: int, pairs_per_part: int | None, records_per_part: int | None
) -> int:
    # A run holds two parts, so it sees about 2/k of the records and 2/k² of the pairs.
    by_pairs = math.ceil(math.sqrt(2 * pairs / pairs_per_part)) if pairs_per_part else 1
    by_records = math.ceil(2 * records / records_per_part) if records_per_part else 1
    return max(1, by_pairs, by_records)


def _split(
    con: duckdb.DuckDBPyConnection, prefix: str, negate: str, size: int, columns: list[str]
) -> list[str]:
    where = f"{negate} {UNIQUE_ID} IN (SELECT id FROM existing_ids)"
    count = _scalar(con, f"SELECT count(*) FROM records WHERE {where}")
    parts = math.ceil(count / size) if count else 0
    names = []
    selected = ", ".join(f'"{c}"' for c in columns)
    for part in range(parts):
        name = f"{prefix}_{part}"
        con.execute(
            f"CREATE TABLE {name} AS SELECT {selected} FROM records "
            f"WHERE {where} AND hash({UNIQUE_ID}) % {parts} = {part}"
        )
        names.append(name)
    return names


def _candidate_pairs(con: duckdb.DuckDBPyConnection, plan: BlockingPlan, table: str) -> int:
    # Counts pairs per shared value, so a pair sharing two name sounds counts twice: an upper bound.
    keys = [f"k{i}" for i in range(len(plan.keys))]
    select = ", ".join(
        f'unnest("{key.array_column}") AS {alias}'
        if key.array_column
        else f'"{key.column}" AS {alias}'
        for key, alias in zip(plan.keys, keys, strict=True)
    )
    present = " AND ".join(f"{alias} IS NOT NULL" for alias in keys)
    return _scalar(
        con,
        f"SELECT coalesce(sum(n * (n - 1) / 2), 0) FROM (SELECT count(*) AS n FROM "
        f"(SELECT {select} FROM {table}) WHERE {present} GROUP BY {', '.join(keys)})",
    )


def _term_frequency_columns(model: dict) -> list[str]:
    return sorted(
        {
            level["tf_adjustment_column"]
            for comparison in model["comparisons"]
            for level in comparison["comparison_levels"]
            if level.get("tf_adjustment_column")
        }
    )


def _scalar(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    return int(con.execute(sql).fetchall()[0][0])
