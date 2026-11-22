from pathlib import Path

import pytest

from kinlink.config import ConfigError, load_project
from tests.conftest import write_config


def test_reads_a_project_and_resolves_paths(tmp_path: Path) -> None:
    project = load_project(
        write_config(
            tmp_path,
            """
            project: demo
            source: {type: csv, path: data/records.csv, id: record_id}
            fields:
              - {name: name, type: person_name, from: [first, last], languages: [ak]}
              - {name: phone, type: phone, from: phone, country_code: "233"}
            decide: {auto_match: 0.98, review: 0.7}
            """,
        )
    )
    assert project.name == "demo"
    assert project.source.options["path"] == str(tmp_path / "data" / "records.csv")
    assert project.fields[0].columns == ("first", "last")
    assert project.fields[0].options == {"languages": ["ak"]}
    assert project.fields[1].columns == ("phone",)
    assert project.thresholds.review == 0.7
    assert project.data_dir == tmp_path / ".kinlink"


def test_fills_secrets_from_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REGISTRY_URL", "mysql://reader:s3cret@db:3306/registry")
    project = load_project(
        write_config(
            tmp_path,
            """
            project: demo
            source: {type: mysql, url: "${REGISTRY_URL}", table: people, id: id}
            fields: [{name: name, type: person_name, from: name}]
            """,
        )
    )
    assert project.source.options["url"] == "mysql://reader:s3cret@db:3306/registry"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            "source: {type: csv, id: id}\nfields: [{name: a, type: phone, from: a}]",
            "needs 'project'",
        ),
        (
            "project: p\nsource: {type: csv}\nfields: [{name: a, type: phone, from: a}]",
            "needs 'id'",
        ),
        ("project: p\nsource: {type: csv, id: id}\nfields: []", "needs 'fields'"),
        ("project: p\nsource: {type: csv, id: id}\nfields: {a: 1}", "non-empty list"),
        (
            "project: p\nsource: {type: csv, id: id}\n"
            "fields: [{name: a, type: phone, from: a}, {name: a, type: phone, from: b}]",
            "unique",
        ),
        (
            "project: p\nsource: {type: csv, id: id}\nfields: [{name: a, type: phone, from: a}]\n"
            "decide: {auto_match: 0.5, review: 0.9}",
            "review <= auto_match",
        ),
        (
            "project: p\nsource: {type: mysql, url: '${MISSING_VAR}', table: t, id: id}\n"
            "fields: [{name: a, type: phone, from: a}]",
            "MISSING_VAR",
        ),
    ],
)
def test_rejects_bad_configs(tmp_path: Path, body: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_project(write_config(tmp_path, body))
