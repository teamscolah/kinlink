from kinlink import batched
from kinlink.evaluate import evaluate
from kinlink.store import QueueView
from kinlink.workspace import Workspace
from tests.conftest import write_config


def test_run_finishes_and_records_counts(ghana_workspace: Workspace) -> None:
    run = ghana_workspace.store.runs()[0]
    assert run.status == "finished"
    assert run.records > 1500
    assert run.pairs > 0


def test_beats_the_exact_match_baseline_by_a_wide_margin(ghana_workspace: Workspace) -> None:
    baseline, auto, review = evaluate(ghana_workspace, "true_person_id")
    assert baseline.method.startswith("Exact")
    assert auto.precision > 0.9
    assert auto.recall > baseline.recall + 0.4
    assert review.recall > 0.85


def test_every_pair_explains_every_field(ghana_workspace: Workspace) -> None:
    page = ghana_workspace.store.queue(QueueView.AUTO, ghana_workspace.project.thresholds, 5)
    for pair in page.pairs:
        assert set(pair.fields) == {"name", "birth", "phone", "ghana_card", "sex", "village"}
        assert pair.probability >= ghana_workspace.project.thresholds.auto_match


def test_a_memory_limit_splits_the_run_without_changing_the_results(
    ghana_workspace: Workspace, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(batched, "RECORDS_PER_MB", 2)
    directory = ghana_workspace.project.data_dir.parent
    config = (directory / "kinlink.yaml").read_text() + "memory_limit: 256MB\nthreads: 2\n"
    limited = Workspace.open(
        write_config(
            tmp_path, config.replace("path: records.csv", f"path: {directory / 'records.csv'}")
        )
    )
    assert limited.project.memory_limit == "256MB"
    limited.run()

    def results(workspace: Workspace) -> tuple[dict, dict]:
        pairs = workspace.store.scored_pairs()
        scores = {
            (a, b): round(p, 9)
            for a, b, p in zip(pairs["id_l"], pairs["id_r"], pairs["probability"], strict=True)
        }
        members = workspace.store._connection.execute(
            "SELECT record_id, cluster_id FROM records"
        ).fetchall()
        return scores, dict(members)

    assert results(limited) == results(ghana_workspace)
