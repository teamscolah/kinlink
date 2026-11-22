from datetime import date

import pandas as pd
import pytest

from kinlink.config import ConfigError, FieldSpec
from kinlink.fields.birth_date import BirthDate, parse_date

TODAY = date(2026, 11, 1)
FORMATS = ("%d/%m/%Y", "%Y-%m-%d", "%d-%b-%y")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("14/03/1978", date(1978, 3, 14)),
        ("1978-03-14", date(1978, 3, 14)),
        ("14-Mar-78", date(1978, 3, 14)),
        ("14-Mar-24", date(2024, 3, 14)),
        ("not a date", None),
        (None, None),
    ],
)
def test_parses_formats_and_two_digit_years(value: str | None, expected: date | None) -> None:
    assert parse_date(value, FORMATS, TODAY) == expected


def field(**options: object) -> BirthDate:
    spec = FieldSpec("birth", "birth_date", ("dob",), {"formats": list(FORMATS), **options})
    return BirthDate.from_spec(spec, today=TODAY)


def test_placeholder_dates_keep_only_the_year() -> None:
    records = pd.DataFrame({"dob": ["01/01/1980", "14/03/1978"]})
    result = field().standardise(records)
    assert pd.isna(result.loc[0, "birth__date"])
    assert result.loc[0, "birth__year"] == 1980
    assert result.loc[1, "birth__date"] == "1978-03-14"


def test_overused_dates_count_as_placeholders() -> None:
    records = pd.DataFrame({"dob": ["15/06/1990"] * 12 + ["14/03/1978"]})
    result = field().standardise(records)
    assert result["birth__date"].isna().sum() == 12


def test_estimated_age_fills_a_missing_year() -> None:
    records = pd.DataFrame({"dob": [None, "14/03/1978"], "age": ["46", "30"]})
    result = field(age_column="age").standardise(records)
    assert result.loc[0, "birth__year"] == 1980
    assert result.loc[1, "birth__year"] == 1978


def test_rejects_unknown_placeholder_setting() -> None:
    with pytest.raises(ConfigError):
        field(placeholders="sometimes")
