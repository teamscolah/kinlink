import json
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest
from splink.internals.exceptions import SplinkException

from kinlink import stream
from kinlink.synthetic.ghana import generate
from kinlink.workspace import Workspace

ROOT = Path(__file__).parent.parent
SAMPLES = ROOT / "contract" / "samples"
PROFILE = SAMPLES / "profile.json"
FIELDS = {"name", "birth", "phone", "ghana_card", "village"}


def link(stdin: str, *flags: str) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "kinlink.cli", "link", "--profile", str(PROFILE)]
    command += ["--input", "-", "--output", "-", "--events", "stderr", *flags]
    return subprocess.run(command, input=stdin, capture_output=True, text=True, check=False)


def events(result: subprocess.CompletedProcess) -> list[dict]:
    return [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]


def pairs(result: subprocess.CompletedProcess) -> list[dict]:
    return [json.loads(line) for line in result.stdout.splitlines()]


@pytest.fixture(scope="module")
def sample_run() -> subprocess.CompletedProcess:
    return link((SAMPLES / "records.csv").read_text())


def test_events_arrive_in_contract_order(sample_run):
    assert sample_run.returncode == 0, sample_run.stderr
    names = [e["event"] for e in events(sample_run)]
    assert names[0] == "started"
    assert names[1:] == ["reading", "learning", "learned", "comparing", "done"]
    assert events(sample_run)[0]["contract"] == 1
    assert set(events(sample_run)[3]["weights"]) <= FIELDS


def test_pairs_follow_the_contract(sample_run):
    found = pairs(sample_run)
    done = events(sample_run)[-1]
    assert found
    assert done["pairs"] == len(found)
    assert done["auto"] + done["review"] == len(found)
    for pair in found:
        assert pair["a"] < pair["b"]
        assert pair["probability"] >= 0.80
        assert pair["band"] == ("auto" if pair["probability"] >= 0.99 else "review")
        assert set(pair["fields"]) == FIELDS
        for reason in pair["fields"].values():
            assert reason["similarity"] is None or 0.0 <= reason["similarity"] <= 1.0


def test_field_values_never_leave_kinlink(sample_run):
    records = pd.read_csv(SAMPLES / "records.csv", dtype=str, keep_default_na=False)
    surnames = {s for s in records["surname"] if len(s) > 3}
    assert not any(surname in sample_run.stdout for surname in surnames)


def test_exact_match_field_has_only_two_levels(sample_run):
    similarities = {p["fields"]["ghana_card"]["similarity"] for p in pairs(sample_run)}
    assert similarities <= {0.0, 1.0, None}


def test_higher_threshold_keeps_fewer_pairs(sample_run):
    strict = link((SAMPLES / "records.csv").read_text(), "--threshold", "0.99")
    assert strict.returncode == 0
    assert all(p["probability"] >= 0.99 for p in pairs(strict))
    assert len(pairs(strict)) < len(pairs(sample_run))


def test_existing_records_are_only_paired_with_new_ones():
    records = pd.read_csv(SAMPLES / "records.csv", dtype=str, keep_default_na=False)
    records["source"] = ["new" if i % 3 == 0 else "existing" for i in range(len(records))]
    result = link(records.to_csv(index=False))
    assert result.returncode == 0, result.stderr
    source = dict(zip(records["record_id"], records["source"], strict=True))
    found = pairs(result)
    assert found
    assert all("new" in (source[p["a"]], source[p["b"]]) for p in found)


def test_missing_column_exits_1_with_an_error_event():
    result = link("record_id,first_name\nA,Ama\n")
    assert result.returncode == 1
    assert events(result)[-1]["event"] == "error"
    assert events(result)[-1]["code"] == 1
    assert "surname" in events(result)[-1]["message"]


def test_threshold_flags_override_the_project_file(tmp_path):
    shutil.copy(ROOT / "examples" / "ghana" / "kinlink.yaml", tmp_path / "kinlink.yaml")
    generate(400, seed=5).to_csv(tmp_path / "records.csv", index=False)
    command = [sys.executable, "-m", "kinlink.cli", "link", str(tmp_path / "kinlink.yaml")]
    subprocess.run([*command, "--threshold", "0.995"], check=True, capture_output=True)
    scores = Workspace.open(tmp_path / "kinlink.yaml").store.scored_pairs()
    assert len(scores)
    assert (scores["probability"] >= 0.995).all()


def test_out_of_memory_wrapped_by_splink_exits_2_without_the_sql(monkeypatch, tmp_path):
    def wrapped_oom(*_args):
        try:
            raise duckdb.OutOfMemoryException("Out of Memory Error: failed to offload data block")
        except duckdb.OutOfMemoryException as error:
            raise SplinkException("Error executing the following sql:\nSELECT 1") from error

    monkeypatch.setattr(stream, "_link", wrapped_oom)
    events_file = tmp_path / "events.jsonl"
    options = stream.StreamOptions(
        profile=PROFILE,
        input="-",
        output="-",
        events=str(events_file),
        threshold=0.8,
        auto_match=0.99,
        memory_limit=None,
        threads=None,
        temp_dir=str(tmp_path),
    )
    code = stream.run(options)
    last = json.loads(events_file.read_text().splitlines()[-1])
    assert code == 2
    assert last["code"] == 2
    assert "failed to offload" in last["message"]
    assert "SELECT" not in last["message"]
