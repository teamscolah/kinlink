import json
import re
from pathlib import Path

from kinlink.config import FieldSpec
from kinlink.fields import build_fields

ROOT = Path(__file__).parent.parent
SPECS = (
    FieldSpec("name", "person_name", ("first", "last"), {}),
    FieldSpec("birth", "birth_date", ("dob",), {}),
    FieldSpec("phone", "phone", ("phone",), {"country_code": "233"}),
    FieldSpec("card", "identifier", ("card",), {}),
    FieldSpec("village", "category", ("village",), {}),
)


def test_every_level_has_a_stable_code_named_after_its_field_type():
    for field, spec in zip(build_fields(SPECS), SPECS, strict=True):
        comparison = field.comparison()
        assert len(comparison.codes) == len(comparison.labels)
        assert len(set(comparison.codes)) == len(comparison.codes)
        for code in comparison.codes:
            assert re.fullmatch(rf"{spec.type}\.[a-z0-9_]+", code), code


def test_codes_do_not_depend_on_the_field_name():
    renamed = (FieldSpec("surname_and_given", "person_name", ("first", "last"), {}),)
    [original, *_] = build_fields(SPECS)
    [other] = build_fields(renamed)
    assert other.comparison().codes == original.comparison().codes


def test_exact_match_keeps_the_codes_of_its_two_levels():
    [exact] = build_fields(
        (FieldSpec("phone", "phone", ("phone",), {"country_code": "233", "match": "exact"}),)
    )
    assert exact.comparison().codes == ("phone.different", "phone.same_number")


def test_contract_lists_every_code():
    contract = (ROOT / "docs" / "cli-contract.md").read_text(encoding="utf-8")
    for field in build_fields(SPECS):
        for code in field.comparison().codes:
            assert f"`{code}`" in contract, code
    assert "`missing`" in contract


def test_sample_pairs_carry_codes():
    lines = (ROOT / "contract" / "samples" / "pairs.jsonl").read_text(encoding="utf-8").splitlines()
    reasons = [r for line in lines for r in json.loads(line)["fields"].values()]
    assert reasons
    assert all("code" in reason for reason in reasons)
