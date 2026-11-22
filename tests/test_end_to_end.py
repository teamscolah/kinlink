from kinlink.evaluate import evaluate
from kinlink.store import QueueView
from kinlink.workspace import Workspace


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
