from __future__ import annotations

import textwrap
from datetime import date
from pathlib import Path

import pytest

from kinlink.synthetic.ghana import generate
from kinlink.workspace import Workspace

AS_OF = date(2026, 11, 1)

GHANA_CONFIG = """
project: test
source:
  type: csv
  path: records.csv
  id: record_id
fields:
  - name: name
    type: person_name
    from: [first_name, other_names, surname]
    languages: [ak, ha, en]
  - name: birth
    type: birth_date
    from: date_of_birth
    formats: ["%d/%m/%Y", "%Y-%m-%d", "%d-%b-%y"]
    age_column: age
  - name: phone
    type: phone
    from: phone
    country_code: "233"
  - name: ghana_card
    type: identifier
    from: ghana_card
  - name: sex
    type: category
    from: sex
  - name: village
    type: category
    from: village
"""


def write_config(directory: Path, body: str) -> Path:
    path = directory / "kinlink.yaml"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


@pytest.fixture(scope="session")
def ghana_workspace(tmp_path_factory: pytest.TempPathFactory) -> Workspace:
    directory = tmp_path_factory.mktemp("ghana")
    generate(1500, seed=11, as_of=AS_OF).to_csv(directory / "records.csv", index=False)
    workspace = Workspace.open(write_config(directory, GHANA_CONFIG))
    workspace.run()
    return workspace
