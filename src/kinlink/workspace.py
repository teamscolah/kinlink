from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from kinlink.batched import clusters, limits_for, link_in_parts, parse_memory
from kinlink.config import Project, load_project
from kinlink.fields import FieldType, build_fields
from kinlink.sources import Source, UploadStore, build_source
from kinlink.store import Store


@dataclass
class Workspace:
    project: Project
    fields: list[FieldType]
    source: Source
    uploads: UploadStore
    store: Store

    @classmethod
    def open(cls, config_path: str | Path) -> Workspace:
        project = load_project(config_path)
        uploads = UploadStore(project.data_dir / "uploads")
        return cls(
            project=project,
            fields=build_fields(project.fields),
            source=build_source(project.source, uploads),
            uploads=uploads,
            store=Store(project.data_dir / "kinlink.duckdb"),
        )

    @property
    def id_column(self) -> str:
        return self.project.source.id_column

    @property
    def source_columns(self) -> list[str]:
        columns = [column for f in self.fields for column in f.source_columns]
        return list(dict.fromkeys([self.id_column, *columns]))

    def run(self) -> int:
        run_id = self.store.start_run()
        try:
            data = self.source.read(self.source_columns)
            records, problems = _with_usable_ids(data.records, self.id_column)
            pairs, link_problems = self._link(records)
            self.store.save_results(
                records,
                self.id_column,
                pairs,
                clusters(records[self.id_column].astype(str).tolist(), pairs),
                [f.name for f in self.fields],
            )
            self.store.finish_run(
                run_id, len(records), len(pairs), data.problems + problems + link_problems
            )
        except Exception as error:
            self.store.fail_run(run_id, str(error))
            raise
        return run_id

    def _link(self, records: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
        with tempfile.TemporaryDirectory(prefix="kinlink-") as work:
            config = {"temp_directory": str(Path(work) / "spill")}
            if self.project.memory_limit:
                config["memory_limit"] = self.project.memory_limit
            if self.project.threads:
                config["threads"] = str(self.project.threads)
            pairs_per_part, records_per_part = limits_for(parse_memory(self.project.memory_limit))
            result = link_in_parts(
                self.fields,
                records,
                self.id_column,
                self.project.thresholds,
                work_dir=Path(work),
                duckdb_config=config,
                pairs_per_part=pairs_per_part,
                records_per_part=records_per_part,
            )
            pairs = pd.concat(list(result.pairs()), ignore_index=True)
        return pairs, result.problems


def _with_usable_ids(records: pd.DataFrame, id_column: str) -> tuple[pd.DataFrame, list[str]]:
    problems = []
    missing = records[id_column].isna()
    if missing.any():
        problems.append(f"{missing.sum()} record(s) without {id_column}, skipped")
    records = records[~missing]
    repeated = records[id_column].duplicated()
    if repeated.any():
        examples = ", ".join(records.loc[repeated, id_column].astype(str).head(5))
        problems.append(
            f"{repeated.sum()} repeated {id_column} value(s), kept the first: {examples}"
        )
    return records[~repeated].reset_index(drop=True), problems
