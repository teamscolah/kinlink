from kinlink.config import FieldSpec
from kinlink.fields import Strength, build_fields
from kinlink.linking import blocking_plans


def fields(*specs: tuple[str, str, dict]) -> list:
    return build_fields(tuple(FieldSpec(n, t, (n,), o) for n, t, o in specs))


def test_strong_keys_block_alone_and_names_pair_with_coarse_keys() -> None:
    plans = blocking_plans(
        fields(
            ("name", "person_name", {}),
            ("birth", "birth_date", {}),
            ("phone", "phone", {"country_code": "233"}),
            ("card", "identifier", {}),
            ("village", "category", {}),
        )
    )
    shapes = {tuple(sorted(p.field_names)) for p in plans}
    assert shapes == {("phone",), ("card",), ("birth", "name"), ("name", "village")}
    assert all(len(p.keys) == 1 for p in plans if p.keys[0].strength is Strength.STRONG)


def test_without_names_coarse_keys_pair_with_each_other() -> None:
    plans = blocking_plans(fields(("birth", "birth_date", {}), ("village", "category", {})))
    assert [tuple(sorted(p.field_names)) for p in plans] == [("birth", "village")]


def test_name_blocking_explodes_tokens_but_trains_on_whole_name() -> None:
    [plan, *_] = [
        p for p in blocking_plans(fields(("name", "person_name", {}), ("birth", "birth_date", {})))
    ]
    assert plan.keys[0].array_column == "name__phonetic_list"
    assert plan.keys[0].column == "name__phonetic"
