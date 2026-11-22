import pandas as pd

from kinlink.config import FieldSpec
from kinlink.fields.person_name import PersonName, name_tokens, phonetic_key
from kinlink.rules import load_name_rules


def test_tokens_ignore_order_case_accents_and_honorifics() -> None:
    rules = load_name_rules(["ak"])
    assert name_tokens("MENSAH Akosua", rules) == ["akosua", "mensah"]
    assert name_tokens("Nana Akosua Mensah", rules) == ["akosua", "mensah"]
    assert name_tokens("Akós Mensah", rules) == ["akosua", "mensah"]


def test_phonetic_key_absorbs_common_spelling_differences() -> None:
    assert phonetic_key("mensah") == phonetic_key("mensa")
    assert phonetic_key("owusu") == phonetic_key("owussu")
    assert phonetic_key("philip") == phonetic_key("filip")
    assert phonetic_key("mensah") != phonetic_key("owusu")


def test_standardise_builds_comparable_columns() -> None:
    field = PersonName.from_spec(
        FieldSpec("name", "person_name", ("first", "last"), {"languages": ["ak"]})
    )
    records = pd.DataFrame({"first": ["Kweku", None], "last": ["Mensah", None]})
    result = field.standardise(records)
    assert result.loc[0, "name__tokens"] == "kwaku mensah"
    assert result.loc[0, "name__token_list"] == ["kwaku", "mensah"]
    assert pd.isna(result.loc[1, "name__tokens"])
