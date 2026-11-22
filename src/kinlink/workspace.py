from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from kinlink.config import Project, load_project
from kinlink.fields import FieldType, build_fields
from kinlink.linking import link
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
            result = link(self.fields, records, self.id_column, self.project.thresholds)
            self.store.save_results(
                records,
                self.id_column,
                result.pairs,
                result.clusters,
                [f.name for f in self.fields],
            )
            self.store.finish_run(run_id, len(records), len(result.pairs), data.problems + problems)
        except Exception as error:
            self.store.fail_run(run_id, str(error))
            raise
        return run_id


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
