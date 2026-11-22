from kinlink.config import FieldSpec
from kinlink.fields import Strength, build_fields
from kinlink.linking import blocking_plans, tighten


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


def test_coarse_key_with_a_dominant_value_is_not_used_for_blocking() -> None:
    specs = (("name", "person_name", {}), ("sex", "category", {}), ("village", "category", {}))
    plans = blocking_plans(fields(*specs), {"sex__value": 0.51, "village__value": 0.03})
    assert {tuple(sorted(p.field_names)) for p in plans} == {("name", "village")}


def test_a_rule_over_the_pair_budget_is_tightened_with_another_key() -> None:
    specs = (("name", "person_name", {}), ("birth", "birth_date", {}), ("village", "category", {}))
    plans = blocking_plans(fields(*specs))
    sizes = {
        ("birth__year", "name__phonetic"): 900,
        ("name__phonetic", "village__value"): 50,
        ("birth__year", "name__phonetic", "village__value"): 40,
        ("birth__date", "name__phonetic"): 10,
    }
    tight, problems = tighten(plans, lambda p: sizes[_columns(p)], budget=100)
    assert {_columns(p) for p in tight} == {
        ("name__phonetic", "village__value"),
        ("birth__year", "name__phonetic", "village__value"),
        ("birth__date", "name__phonetic"),
    }
    assert len(problems) == 1
    assert "birth" in problems[0]


def test_a_rule_still_over_budget_after_tightening_is_left_out() -> None:
    specs = (("name", "person_name", {}), ("village", "category", {}))
    plans = blocking_plans(fields(*specs))
    tight, problems = tighten(plans, lambda _plan: 1_000, budget=100)
    assert tight == []
    assert len(problems) == 1


def _columns(plan) -> tuple[str, ...]:
    return tuple(sorted(key.column for key in plan.keys))


def test_a_shared_name_sound_narrows_to_all_name_sounds_alike() -> None:
    specs = (("name", "person_name", {}), ("birth", "birth_date", {}))
    plans = blocking_plans(fields(*specs))

    def size(plan) -> int:
        exploded = any(key.array_column for key in plan.keys)
        return 900 if exploded and "birth__year" in _columns(plan) else 10

    tight, _ = tighten(plans, size, budget=100)
    whole = [p for p in tight if not any(key.array_column for key in p.keys)]
    assert {_columns(p) for p in whole} == {("birth__year", "name__phonetic")}
