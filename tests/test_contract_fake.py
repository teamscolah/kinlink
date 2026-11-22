import json
import subprocess
import sys
from pathlib import Path

CONTRACT = Path(__file__).parent.parent / "contract"
FAKE = CONTRACT / "fake_kinlink.py"
PROFILE = CONTRACT / "samples" / "profile.json"
HEADER = "record_id,first_name,other_names,surname,date_of_birth,phone,ghana_card,village"


def run(stdin: str, *extra: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    command = [sys.executable, "-I", str(FAKE), "link", "--profile", str(PROFILE)]
    command += ["--input", "-", "--output", "-", "--events", "stderr", *extra]
    return subprocess.run(
        command, input=stdin, capture_output=True, text=True, env=env, check=False
    )


def events(result: subprocess.CompletedProcess) -> list[dict]:
    return [json.loads(line) for line in result.stderr.splitlines()]


def test_sample_records_follow_the_contract():
    result = run((CONTRACT / "samples" / "records.csv").read_text())
    assert result.returncode == 0
    pairs = [json.loads(line) for line in result.stdout.splitlines()]
    assert pairs
    for pair in pairs:
        assert pair["a"] < pair["b"]
        assert pair["band"] in ("auto", "review")
        assert set(pair["fields"]) == {"name", "birth", "phone", "ghana_card", "village"}
    names = [event["event"] for event in events(result)]
    assert names[0] == "started"
    assert names[-1] == "done"
    assert events(result)[-1]["pairs"] == len(pairs)


def test_existing_records_are_only_compared_with_new_ones():
    rows = [
        "A,Ama,,Mensah,,0244,,,existing",
        "B,Ama,,Mensah,,0244,,,existing",
        "C,Ama,,Mensah,,0244,,,new",
    ]
    result = run("\n".join([HEADER + ",source", *rows]) + "\n")
    pairs = {(p["a"], p["b"]) for p in map(json.loads, result.stdout.splitlines())}
    assert pairs == {("A", "C"), ("B", "C")}


def test_missing_column_exits_1_with_an_error_event():
    result = run("record_id,first_name\nA,Ama\n")
    assert result.returncode == 1
    assert events(result)[-1]["event"] == "error"
    assert events(result)[-1]["code"] == 1


def test_forced_failure_exit_code():
    result = run(HEADER + "\nA,Ama,,Mensah,,0244,,\n", env={"KINLINK_FAKE_EXIT": "2"})
    assert result.returncode == 2
    assert events(result)[-1] == {
        "event": "error",
        "code": 2,
        "message": "forced failure (KINLINK_FAKE_EXIT)",
    }
