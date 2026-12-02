import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from kinlink.batched import clusters, link_in_parts, load_records, parse_memory
from kinlink.config import Thresholds, parse_fields
from kinlink.fields import build_fields
from kinlink.synthetic.ghana import generate

PROFILE = Path(__file__).parent.parent / "contract" / "samples" / "profile.json"
THRESHOLDS = Thresholds(auto_match=0.99, review=0.8)


@pytest.fixture(scope="module")
def fields() -> list:
    return build_fields(parse_fields(json.loads(PROFILE.read_text())["fields"]))


@pytest.fixture(scope="module")
def records() -> pd.DataFrame:
    frame = generate(2000, seed=7).fillna("").replace("", None)
    return frame.drop(columns=["true_person_id"])


def run(fields, records, tmp_path, existing=frozenset(), **limits) -> tuple[pd.DataFrame, list]:
    events = []
    tmp_path.mkdir(parents=True, exist_ok=True)
    result = link_in_parts(
        fields,
        records,
        records.columns[0],
        THRESHOLDS,
        existing=existing,
        work_dir=tmp_path,
        on_event=lambda name, **values: events.append((name, values)),
        **limits,
    )
    pairs = pd.concat(list(result.pairs()), ignore_index=True)
    return pairs, events


def keyed(pairs: pd.DataFrame) -> dict[tuple[str, str], float]:
    return {
        tuple(sorted((a, b))): round(p, 9)
        for a, b, p in zip(pairs["id_l"], pairs["id_r"], pairs["probability"], strict=True)
    }


def test_parts_give_the_same_pairs_as_one_run(fields, records, tmp_path):
    whole, whole_events = run(fields, records, tmp_path / "one")
    split, split_events = run(
        fields, records, tmp_path / "parts", pairs_per_part=500, chunk_size=300
    )

    assert ("comparing", {"part": 1, "of": 1}) in whole_events
    parts = [values for name, values in split_events if name == "comparing"]
    assert parts[-1]["of"] > 1
    assert [p["part"] for p in parts] == list(range(1, parts[-1]["of"] + 1))
    assert keyed(split) == keyed(whole)


def test_existing_records_are_never_paired_with_each_other(fields, records, tmp_path):
    ids = records[records.columns[0]].astype(str)
    existing = frozenset(ids[ids.index % 3 != 0])
    whole, _ = run(fields, records, tmp_path / "one")
    split, _ = run(fields, records, tmp_path / "parts", existing=existing, pairs_per_part=500)

    expected = {k: p for k, p in keyed(whole).items() if not set(k) <= existing}
    assert keyed(split) == expected


def test_learning_uses_a_sample_of_a_large_population(fields, records, tmp_path):
    pairs, events = run(fields, records, tmp_path, sample_size=1000)
    learned = dict(events)["learned"]["weights"]
    assert set(learned) == {f.name for f in fields}
    assert len(pairs) > 0


@pytest.mark.parametrize(
    ("text", "megabytes"),
    [("600MB", 600), ("1.5GB", 1536), ("2GiB", 2048), ("512 mb", 512), (None, None)],
)
def test_memory_limits_are_read_in_megabytes(text, megabytes):
    assert parse_memory(text) == megabytes


def test_loading_in_chunks_matches_standardising_everything_at_once(fields, records):
    con = duckdb.connect()
    load_records(con, fields, records, records.columns[0], chunk_size=300)
    loaded = con.execute("SELECT * FROM records ORDER BY unique_id").df()
    one_go = duckdb.connect()
    load_records(one_go, fields, records, records.columns[0], chunk_size=len(records))
    whole = one_go.execute("SELECT * FROM records ORDER BY unique_id").df()
    assert list(loaded.columns) == list(whole.columns)
    for column in ("name__tokens", "phone__e164", "birth__date", "birth__year", "village__value"):
        assert loaded[column].astype(str).tolist() == whole[column].astype(str).tolist(), column


def test_a_date_used_too_often_is_found_across_chunks():
    [birth] = build_fields(parse_fields([{"name": "birth", "type": "birth_date", "from": "dob"}]))
    dates = ["1990-06-15"] * 30 + [f"1980-03-{day:02d}" for day in range(1, 29)] * 2
    frame = pd.DataFrame({"id": [f"R{i}" for i in range(len(dates))], "dob": dates})
    con = duckdb.connect()
    load_records(con, [birth], frame, "id", chunk_size=10)
    overused = con.execute(
        "SELECT count(*) FROM records WHERE birth__date IS NULL AND birth__year = 1990"
    ).fetchall()[0][0]
    assert overused == 30


def test_clusters_join_pairs_into_groups_named_by_their_smallest_id():
    pairs = pd.DataFrame({"id_l": ["C", "B", "E"], "id_r": ["B", "A", "F"]})
    found = clusters(["A", "B", "C", "D", "E", "F"], pairs)
    assert dict(zip(found["record_id"], found["cluster_id"], strict=True)) == {
        "A": "A",
        "B": "A",
        "C": "A",
        "D": "D",
        "E": "E",
        "F": "E",
    }


def test_identifiers_nobody_shares_do_not_stop_the_run(fields, records, tmp_path):
    unique = records.copy()
    unique["ghana_card"] = [f"GHA-{i:09d}-1" for i in range(len(unique))]
    pairs, _ = run(fields, unique, tmp_path)
    assert len(pairs) > 0


def test_a_register_where_nothing_agrees_is_scored_with_standard_weights(fields, tmp_path):
    distinct = pd.DataFrame(
        {
            "record_id": [f"R{i}" for i in range(6)],
            "first_name": ["Ama", "Kofi", "Yaw", "Esi", "Kwame", "Abena"],
            "other_names": [None] * 6,
            "surname": ["Mensah", "Owusu", "Boateng", "Asante", "Darko", "Quaye"],
            "date_of_birth": [f"0{i + 1}/0{i + 1}/198{i}" for i in range(6)],
            "phone": [f"02441000{i:02d}" for i in range(6)],
            "ghana_card": [f"GHA-00000000{i}-1" for i in range(6)],
            "village": ["Ejisu", "Wantugu", "Tamale", "Ho", "Bawku", "Kumasi"],
        }
    )
    result = link_in_parts(fields, distinct, "record_id", THRESHOLDS, work_dir=tmp_path)
    list(result.pairs())
    assert any("standard weights" in problem for problem in result.problems)
