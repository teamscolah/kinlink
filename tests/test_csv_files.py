from pathlib import Path

from kinlink.sources.csv_files import read_csv_file


def test_reads_excel_style_semicolon_windows_1252(tmp_path: Path) -> None:
    path = tmp_path / "export.csv"
    path.write_bytes("Name;Village\nAkosua Mensah;Kpone\n\nAfi Kumah;Hò\n".encode("cp1252"))
    csv_file = read_csv_file(path)
    assert csv_file.delimiter == ";"
    assert csv_file.encoding == "cp1252"
    assert csv_file.records["Village"].tolist() == ["Kpone", "Hò"]


def test_reports_rows_with_the_wrong_number_of_values(tmp_path: Path) -> None:
    path = tmp_path / "broken.csv"
    path.write_text("a,b\n1,2\n3\n4,5,6\n7,8\n", encoding="utf-8")
    csv_file = read_csv_file(path)
    assert len(csv_file.records) == 2
    assert csv_file.problems == [
        "broken.csv line 3: 1 values, expected 2",
        "broken.csv line 4: 3 values, expected 2",
    ]


def test_handles_utf8_byte_order_mark_and_blank_cells(tmp_path: Path) -> None:
    path = tmp_path / "bom.csv"
    path.write_bytes("﻿id,name\n1,\n".encode())
    csv_file = read_csv_file(path)
    assert csv_file.headers == ["id", "name"]
    assert csv_file.records.loc[0, "name"] is None
