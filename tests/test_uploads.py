from pathlib import Path

import pytest

from kinlink.sources import FILE_COLUMN
from kinlink.sources.csv_source import CsvSource
from kinlink.sources.uploads import UploadNotFoundError, UploadStore, suggest_mapping


def test_suggests_columns_with_matching_names() -> None:
    assert suggest_mapping(["ID", "First Name", "DOB"], ["id", "first_name", "phone"]) == {
        "id": "ID",
        "first_name": "First Name",
    }


def test_remembers_a_mapping_for_files_with_the_same_headers(tmp_path: Path) -> None:
    store = UploadStore(tmp_path)
    first = store.save("october.csv", b"ID,Full Name\n1,Ama\n")
    assert first.mapping == {}
    store.set_mapping(first.id, {"record_id": "ID", "name": "Full Name"})
    second = store.save("november.csv", b"Full Name,ID\nYaw,2\n")
    assert second.mapping == {"record_id": "ID", "name": "Full Name"}


def test_csv_source_reads_mapped_uploads_and_skips_unmapped(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    mapped = store.save("partner.csv", b"ID,Full Name\n1,Ama Mensah\n")
    store.set_mapping(mapped.id, {"record_id": "ID", "name": "Full Name"})
    store.save("other.csv", b"x,y\n1,2\n")
    data = CsvSource(None, store).read(["record_id", "name"])
    assert data.records.to_dict("records") == [
        {"record_id": "1", "name": "Ama Mensah", FILE_COLUMN: "partner.csv"}
    ]
    assert data.problems == ["other.csv: columns not mapped yet, skipped"]


def test_delete_removes_the_file_and_rejects_unsafe_ids(tmp_path: Path) -> None:
    store = UploadStore(tmp_path)
    upload = store.save("a.csv", b"a\n1\n")
    store.delete(upload.id)
    assert store.all() == []
    with pytest.raises(UploadNotFoundError):
        store.get("../../etc/passwd")
