from kinlink.synthetic.ghana import COLUMNS, generate
from tests.conftest import AS_OF


def test_is_reproducible_for_a_seed() -> None:
    first = generate(200, seed=3, as_of=AS_OF)
    second = generate(200, seed=3, as_of=AS_OF)
    assert first.equals(second)


def test_produces_people_with_duplicate_records() -> None:
    records = generate(1000, seed=3, as_of=AS_OF)
    assert list(records.columns) == COLUMNS
    assert records["true_person_id"].nunique() == 1000
    assert len(records) > 1200
    assert records["record_id"].is_unique
