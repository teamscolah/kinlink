from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path

import duckdb
import pandas as pd

from kinlink.config import Thresholds

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, started_at TIMESTAMP, finished_at TIMESTAMP, status VARCHAR,
    records INTEGER, pairs INTEGER, problems JSON, error VARCHAR
);
CREATE TABLE IF NOT EXISTS records (record_id VARCHAR PRIMARY KEY, cluster_id VARCHAR, data JSON);
CREATE TABLE IF NOT EXISTS pairs (
    id_l VARCHAR, id_r VARCHAR, probability DOUBLE, weight DOUBLE, fields JSON,
    PRIMARY KEY (id_l, id_r)
);
CREATE TABLE IF NOT EXISTS decisions (
    id_l VARCHAR, id_r VARCHAR, decision VARCHAR, note VARCHAR, decided_at TIMESTAMP,
    PRIMARY KEY (id_l, id_r)
);
"""


class Decision(Enum):
    SAME = "same"
    DIFFERENT = "different"
    UNSURE = "unsure"


class QueueView(Enum):
    REVIEW = "review"
    AUTO = "auto"
    DECIDED = "decided"


@dataclass(frozen=True)
class Run:
    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    records: int | None
    pairs: int | None
    problems: list[str]
    error: str | None


@dataclass(frozen=True)
class FieldScore:
    level: str
    weight: float


@dataclass(frozen=True)
class Pair:
    id_l: str
    id_r: str
    probability: float
    weight: float
    fields: dict[str, FieldScore]
    decision: Decision | None
    note: str | None


@dataclass(frozen=True)
class Page:
    pairs: list[Pair]
    total: int


def ordered(id_a: str, id_b: str) -> tuple[str, str]:
    return (id_a, id_b) if id_a <= id_b else (id_b, id_a)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = duckdb.connect(str(path))
        self._lock = threading.Lock()
        with self._lock:
            self._connection.execute(_SCHEMA)
            self._connection.execute(
                "UPDATE runs SET status = 'failed', error = 'interrupted', finished_at = now() "
                "WHERE status = 'running'"
            )

    def close(self) -> None:
        self._connection.close()

    def start_run(self) -> int:
        with self._lock:
            run_id = self._connection.execute(
                "SELECT coalesce(max(id), 0) + 1 FROM runs"
            ).fetchone()[0]
            self._connection.execute(
                "INSERT INTO runs (id, started_at, status) VALUES (?, now(), 'running')", [run_id]
            )
        return run_id

    def finish_run(self, run_id: int, records: int, pairs: int, problems: list[str]) -> None:
        with self._lock:
            self._connection.execute(
                "UPDATE runs SET finished_at = now(), status = 'finished', records = ?, pairs = ?, "
                "problems = ? WHERE id = ?",
                [records, pairs, json.dumps(problems[:200]), run_id],
            )

    def fail_run(self, run_id: int, error: str) -> None:
        with self._lock:
            self._connection.execute(
                "UPDATE runs SET finished_at = now(), status = 'failed', error = ? WHERE id = ?",
                [error, run_id],
            )

    def is_running(self) -> bool:
        with self._lock:
            row = self._connection.execute("SELECT count(*) FROM runs WHERE status = 'running'")
            return row.fetchone()[0] > 0

    def runs(self) -> list[Run]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, started_at, finished_at, status, records, pairs, problems, error "
                "FROM runs ORDER BY id DESC"
            ).fetchall()
        return [Run(*row[:6], json.loads(row[6]) if row[6] else [], row[7]) for row in rows]

    def save_results(
        self,
        records: pd.DataFrame,
        id_column: str,
        pairs: pd.DataFrame,
        clusters: pd.DataFrame,
        fields: list[str],
    ) -> None:
        record_rows = records.astype(object).where(records.notna(), None)
        record_ids = record_rows[id_column].astype(str)
        cluster_of = dict(
            zip(clusters["record_id"].astype(str), clusters["cluster_id"].astype(str), strict=True)
        )
        record_table = pd.DataFrame(
            {
                "record_id": record_ids,
                "cluster_id": record_ids.map(cluster_of),
                "data": [json.dumps(row, default=str) for row in record_rows.to_dict("records")],
            }
        )
        ids = [ordered(a, b) for a, b in zip(pairs["id_l"], pairs["id_r"], strict=True)]
        pair_table = pd.DataFrame(
            {
                "id_l": [a for a, _ in ids],
                "id_r": [b for _, b in ids],
                "probability": pairs["probability"],
                "weight": pairs["weight"],
                "fields": [
                    json.dumps({f: [row[f"{f}__level"], row[f"{f}__weight"]] for f in fields})
                    for row in pairs.to_dict("records")
                ],
            }
        )
        with self._lock:
            self._connection.register("new_records", record_table)
            self._connection.register("new_pairs", pair_table)
            try:
                self._connection.execute("BEGIN")
                self._connection.execute("DELETE FROM records")
                self._connection.execute("DELETE FROM pairs")
                self._connection.execute("INSERT INTO records SELECT * FROM new_records")
                self._connection.execute("INSERT INTO pairs SELECT * FROM new_pairs")
                self._connection.execute("COMMIT")
            except duckdb.Error:
                self._connection.execute("ROLLBACK")
                raise
            finally:
                self._connection.unregister("new_records")
                self._connection.unregister("new_pairs")

    def queue(
        self, view: QueueView, thresholds: Thresholds, limit: int = 50, offset: int = 0
    ) -> Page:
        if view is QueueView.REVIEW:
            condition = "d.decision IS NULL AND p.probability >= ? AND p.probability < ?"
            bounds: list[float] = [thresholds.review, thresholds.auto_match]
            order = "p.probability DESC"
        elif view is QueueView.AUTO:
            condition = "d.decision IS NULL AND p.probability >= ?"
            bounds = [thresholds.auto_match]
            order = "p.probability"
        else:
            condition = "d.decision IS NOT NULL"
            bounds = []
            order = "d.decided_at DESC"
        base = f"FROM pairs p LEFT JOIN decisions d USING (id_l, id_r) WHERE {condition}"
        with self._lock:
            total = self._connection.execute(f"SELECT count(*) {base}", bounds).fetchone()[0]
            rows = self._connection.execute(
                f"SELECT p.id_l, p.id_r, p.probability, p.weight, p.fields, d.decision, d.note "
                f"{base} ORDER BY {order}, p.id_l, p.id_r LIMIT ? OFFSET ?",
                [*bounds, limit, offset],
            ).fetchall()
        return Page([_pair(row) for row in rows], total)

    def pair(self, id_a: str, id_b: str) -> Pair | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT p.id_l, p.id_r, p.probability, p.weight, p.fields, d.decision, d.note "
                "FROM pairs p LEFT JOIN decisions d USING (id_l, id_r) "
                "WHERE p.id_l = ? AND p.id_r = ?",
                list(ordered(id_a, id_b)),
            ).fetchone()
        return _pair(row) if row else None

    def records(self, record_ids: list[str]) -> dict[str, dict[str, object]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT record_id, data FROM records WHERE list_contains(?, record_id)",
                [record_ids],
            ).fetchall()
        return {record_id: json.loads(data) for record_id, data in rows}

    def cluster_members(self, record_id: str) -> list[str]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT record_id FROM records WHERE cluster_id = "
                "(SELECT cluster_id FROM records WHERE record_id = ?) ORDER BY record_id",
                [record_id],
            ).fetchall()
        return [row[0] for row in rows]

    def decide(self, id_a: str, id_b: str, decision: Decision, note: str | None) -> None:
        with self._lock:
            self._connection.execute(
                "INSERT OR REPLACE INTO decisions VALUES (?, ?, ?, ?, now())",
                [*ordered(id_a, id_b), decision.value, note or None],
            )

    def scored_pairs(self) -> pd.DataFrame:
        with self._lock:
            return self._connection.execute("SELECT id_l, id_r, probability FROM pairs").df()


def _pair(row: tuple) -> Pair:
    fields = {
        name: FieldScore(level, weight) for name, (level, weight) in json.loads(row[4]).items()
    }
    decision = Decision(row[5]) if row[5] else None
    return Pair(row[0], row[1], row[2], row[3], fields, decision, row[6])
