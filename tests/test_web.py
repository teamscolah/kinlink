from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kinlink.store import QueueView
from kinlink.synthetic.ghana import generate
from kinlink.web.app import create_app
from kinlink.workspace import Workspace
from tests.conftest import AS_OF, GHANA_CONFIG, write_config


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> Workspace:
    directory: Path = tmp_path_factory.mktemp("web")
    generate(400, seed=5, as_of=AS_OF).to_csv(directory / "records.csv", index=False)
    workspace = Workspace.open(write_config(directory, GHANA_CONFIG))
    workspace.run()
    return workspace


@pytest.fixture(scope="module")
def client(workspace: Workspace) -> TestClient:
    return TestClient(create_app(workspace))


def test_queue_lists_pairs(client: TestClient) -> None:
    response = client.get("/queue/auto")
    assert response.status_code == 200
    assert "Auto-matched" in response.text
    assert "/pairs/" in response.text


def test_pair_page_shows_both_records_and_reasons(client: TestClient, workspace: Workspace) -> None:
    pair = workspace.store.queue(QueueView.AUTO, workspace.project.thresholds, 1).pairs[0]
    response = client.get(f"/pairs/{pair.id_l}/{pair.id_r}")
    assert response.status_code == 200
    assert pair.id_l in response.text and pair.id_r in response.text
    assert "likely the same person" in response.text


def test_not_the_same_moves_a_pair_to_decided(client: TestClient, workspace: Workspace) -> None:
    thresholds = workspace.project.thresholds
    pair = workspace.store.queue(QueueView.AUTO, thresholds, 1).pairs[0]
    response = client.post(
        f"/pairs/{pair.id_r}/{pair.id_l}",
        data={"decision": "different", "note": "siblings", "view": "auto"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    decided = workspace.store.pair(pair.id_l, pair.id_r)
    assert decided.decision.value == "different" and decided.note == "siblings"
    auto_ids = {
        (p.id_l, p.id_r) for p in workspace.store.queue(QueueView.AUTO, thresholds, 10_000).pairs
    }
    assert (pair.id_l, pair.id_r) not in auto_ids


def test_unknown_pair_is_404(client: TestClient) -> None:
    assert client.get("/pairs/nope/nada").status_code == 404


def test_upload_map_and_run(client: TestClient, workspace: Workspace) -> None:
    before = workspace.store.runs()[0].records
    csv = (
        "ID,Given,Middle,Family,DOB,Age,Mobile,Card,Gender,Town\n"
        "X-1,Ama,,Mensah,01/02/1990,,0244000001,,F,Kpone\n"
    )
    response = client.post(
        "/uploads", files={"file": ("partner.csv", csv, "text/csv")}, follow_redirects=False
    )
    upload_path = response.headers["location"]
    assert "Match the columns" in client.get(upload_path).text
    columns = [
        "record_id",
        "first_name",
        "other_names",
        "surname",
        "date_of_birth",
        "age",
        "phone",
        "ghana_card",
        "sex",
        "village",
    ]
    headers = ["ID", "Given", "Middle", "Family", "DOB", "Age", "Mobile", "Card", "Gender", "Town"]
    form = {f"map__{c}": h for c, h in zip(columns, headers, strict=True)}
    assert client.post(upload_path, data=form, follow_redirects=False).status_code == 303
    workspace.run()
    assert workspace.store.runs()[0].records == before + 1


def test_mapping_must_cover_every_column(client: TestClient) -> None:
    response = client.post(
        "/uploads", files={"file": ("x.csv", "a,b\n1,2\n", "text/csv")}, follow_redirects=False
    )
    assert client.post(response.headers["location"], data={}).status_code == 400
