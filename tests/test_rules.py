import pytest

from kinlink.config import ConfigError
from kinlink.rules import available_languages, load_name_rules


def test_lists_shipped_languages() -> None:
    assert {"ak", "ha", "en"} <= set(available_languages())


def test_maps_spellings_to_one_canonical_name() -> None:
    rules = load_name_rules(["ak", "ha"])
    assert rules.canonical("kweku") == "kwaku"
    assert rules.canonical("muhammad") == "mohammed"
    assert rules.canonical("kwaku") == "kwaku"
    assert "alhaji" in rules.honorifics
    assert "mr" in rules.honorifics


def test_rejects_unknown_language() -> None:
    with pytest.raises(ConfigError, match="no name rules for xx"):
        load_name_rules(["xx"])
