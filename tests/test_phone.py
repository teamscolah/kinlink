import pytest

from kinlink.config import ConfigError, FieldSpec
from kinlink.fields.phone import Phone, to_e164


@pytest.mark.parametrize(
    "value",
    ["0244123456", "+233 24 412 3456", "233244123456", "00233244123456", "+233 0244 123 456"],
)
def test_normalises_ghanaian_formats(value: str) -> None:
    assert to_e164(value, "233") == "+233244123456"


@pytest.mark.parametrize("value", ["2.33244E+11", "12345", "", None])
def test_rejects_values_that_lost_digits(value: str | None) -> None:
    assert to_e164(value, "233") is None


def test_needs_a_numeric_country_code() -> None:
    with pytest.raises(ConfigError, match="country_code"):
        Phone.from_spec(FieldSpec("phone", "phone", ("phone",), {}))
