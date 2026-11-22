from __future__ import annotations

from dataclasses import dataclass
from glob import glob
from pathlib import Path

import pandas as pd

from kinlink.sources.base import FILE_COLUMN, SourceData, SourceError, select_columns
from kinlink.sources.csv_files import CsvFile, read_csv_file
from kinlink.sources.uploads import UploadStore


@dataclass(frozen=True)
class CsvSource:
    pattern: str | None
    uploads: UploadStore

    def read(self, columns: list[str]) -> SourceData:
        frames: list[pd.DataFrame] = []
        problems: list[str] = []
        for path in sorted(glob(self.pattern)) if self.pattern else []:
            csv_file = _read(Path(path))
            problems.extend(csv_file.problems)
            frames.append(select_columns(csv_file.records, columns, Path(path).name))
        for upload in self.uploads.all():
            if not upload.mapping:
                problems.append(f"{upload.original_name}: columns not mapped yet, skipped")
                continue
            csv_file = self.uploads.csv(upload.id)
            problems.extend(csv_file.problems)
            mapped = pd.DataFrame(
                {column: csv_file.records[header] for column, header in upload.mapping.items()}
            ).assign(**{FILE_COLUMN: upload.original_name})
            frames.append(select_columns(mapped, columns, upload.original_name))
        if not frames:
            raise SourceError("no CSV files to read: check source.path or upload a file")
        return SourceData(pd.concat(frames, ignore_index=True), problems)


def _read(path: Path) -> CsvFile:
    csv_file = read_csv_file(path)
    csv_file.records[FILE_COLUMN] = path.name
    return csv_file
