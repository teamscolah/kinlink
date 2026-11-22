import pandas as pd
import pytest

from kinlink.config import ConfigError, FieldSpec
from kinlink.fields import BlockingKey, Comparison, build_fields, register_field_type
from kinlink.fields.category import normalise_category
from kinlink.fields.identifier import Identifier


def test_identifier_validates_and_strips_separators() -> None:
    field = Identifier.from_spec(
        FieldSpec("card", "identifier", ("card",), {"pattern": r"GHA-\d{9}-\d"})
    )
    assert field.normalise(" gha-123456789-1 ") == "GHA1234567891"
    assert field.normalise("GHA-12345-1") is None


def test_category_normalises_case_spacing_and_hyphens() -> None:
    assert normalise_category(" Kpone-Katamanso ") == "kpone katamanso"
    assert normalise_category("") is None


def test_unknown_field_type_lists_known_types() -> None:
    with pytest.raises(ConfigError, match="known types: birth_date, category"):
        build_fields((FieldSpec("x", "fingerprint", ("x",), {}),))


def test_unknown_option_is_rejected() -> None:
    with pytest.raises(ConfigError, match="unknown options: colour"):
        build_fields((FieldSpec("sex", "category", ("sex",), {"colour": "blue"}),))


def test_custom_field_types_can_be_registered() -> None:
    register_field_type("upper_category", lambda spec: _Upper(spec.name, spec.columns))
    [field] = build_fields((FieldSpec("tribe", "upper_category", ("tribe",), {}),))
    assert field.standardise(pd.DataFrame({"tribe": ["ewe"]})).iloc[0, 0] == "EWE"


class _Upper:
    def __init__(self, name: str, columns: tuple[str, ...]) -> None:
        self.name = name
        self.source_columns = columns

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame({f"{self.name}__value": records[self.source_columns[0]].str.upper()})

    def comparison(self) -> Comparison:
        raise NotImplementedError

    def blocking_keys(self) -> list[BlockingKey]:
        return []
