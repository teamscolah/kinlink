import pytest

from kinlink.config import ConfigError, FieldSpec
from kinlink.fields import build_fields


def field(options: dict):
    [built] = build_fields((FieldSpec("name", "person_name", ("first", "last"), options),))
    return built


def test_exact_keeps_only_the_strongest_level():
    full = field({}).comparison()
    exact = field({"match": "exact"}).comparison()
    assert exact.labels == (full.labels[0], full.labels[-1])
    assert len(exact.labels) == 2


def test_levels_is_the_default():
    assert field({"match": "levels"}).comparison().labels == field({}).comparison().labels


def test_exact_field_keeps_its_blocking_and_columns():
    assert field({"match": "exact"}).blocking_keys() == field({}).blocking_keys()
    assert field({"match": "exact"}).source_columns == ("first", "last")


def test_unknown_match_value_is_refused():
    with pytest.raises(ConfigError, match="match"):
        field({"match": "fuzzy"})


def test_exact_birth_date_calls_a_mismatch_different():
    [birth] = build_fields((FieldSpec("birth", "birth_date", ("dob",), {"match": "exact"}),))
    assert birth.comparison().labels == ("different", "same date")
    assert birth.comparison().codes == ("birth_date.different", "birth_date.same_date")
