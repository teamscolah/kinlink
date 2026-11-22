from __future__ import annotations

import json
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from kinlink.sources.csv_files import CsvFile, read_csv_file

_UPLOAD_ID = re.compile(r"\d{14}-[0-9a-f]{6}")


class UploadNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class Upload:
    id: str
    original_name: str
    uploaded_at: str
    mapping: dict[str, str]


def suggest_mapping(headers: list[str], expected: list[str]) -> dict[str, str]:
    by_key = {_key(header): header for header in headers}
    return {column: by_key[_key(column)] for column in expected if _key(column) in by_key}


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


class UploadStore:
    def __init__(self, directory: Path):
        self._directory = directory

    def save(self, original_name: str, data: bytes) -> Upload:
        self._directory.mkdir(parents=True, exist_ok=True)
        upload_id = f"{datetime.now(UTC):%Y%m%d%H%M%S}-{secrets.token_hex(3)}"
        self._csv_path(upload_id).write_bytes(data)
        mapping = self._remembered().get(_signature(self.csv(upload_id).headers), {})
        upload = Upload(upload_id, Path(original_name).name, datetime.now(UTC).isoformat(), mapping)
        self._write(upload)
        return upload

    def get(self, upload_id: str) -> Upload:
        path = self._meta_path(upload_id)
        if not path.exists():
            raise UploadNotFoundError(upload_id)
        return Upload(**json.loads(path.read_text(encoding="utf-8")))

    def all(self) -> list[Upload]:
        if not self._directory.exists():
            return []
        ids = sorted(p.stem for p in self._directory.glob("*.json") if _UPLOAD_ID.fullmatch(p.stem))
        return [self.get(upload_id) for upload_id in ids]

    def csv(self, upload_id: str) -> CsvFile:
        return read_csv_file(self._csv_path(upload_id))

    def set_mapping(self, upload_id: str, mapping: dict[str, str]) -> Upload:
        upload = Upload(**{**asdict(self.get(upload_id)), "mapping": mapping})
        self._write(upload)
        remembered = self._remembered()
        remembered[_signature(self.csv(upload_id).headers)] = mapping
        self._mappings_path().write_text(json.dumps(remembered, indent=2), encoding="utf-8")
        return upload

    def delete(self, upload_id: str) -> None:
        self.get(upload_id)
        self._csv_path(upload_id).unlink(missing_ok=True)
        self._meta_path(upload_id).unlink()

    def _write(self, upload: Upload) -> None:
        self._meta_path(upload.id).write_text(
            json.dumps(asdict(upload), indent=2), encoding="utf-8"
        )

    def _remembered(self) -> dict[str, dict[str, str]]:
        path = self._mappings_path()
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def _csv_path(self, upload_id: str) -> Path:
        return self._directory / f"{_checked(upload_id)}.csv"

    def _meta_path(self, upload_id: str) -> Path:
        return self._directory / f"{_checked(upload_id)}.json"

    def _mappings_path(self) -> Path:
        return self._directory / "mappings.json"


def _signature(headers: list[str]) -> str:
    return "|".join(sorted(_key(header) for header in headers))


def _checked(upload_id: str) -> str:
    if not _UPLOAD_ID.fullmatch(upload_id):
        raise UploadNotFoundError(upload_id)
    return upload_id
