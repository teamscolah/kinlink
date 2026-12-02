from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from itertools import combinations
from typing import TYPE_CHECKING

import pandas as pd
from splink import Linker, block_on

from kinlink.fields import BlockingKey, Comparison, FieldType, Strength

if TYPE_CHECKING:
    from splink.internals.blocking_rule_creator import BlockingRuleCreator

UNIQUE_ID = "unique_id"


@dataclass(frozen=True)
class BlockingPlan:
    keys: tuple[BlockingKey, ...]
    field_names: frozenset[str]

    def rule(self) -> BlockingRuleCreator:
        columns = [key.array_column or key.column for key in self.keys]
        arrays = [key.array_column for key in self.keys if key.array_column]
        return block_on(*columns, arrays_to_explode=arrays or None)

    def training_rule(self) -> BlockingRuleCreator:
        return block_on(*(key.column for key in self.keys))


# A coarse key whose commonest value covers this share of records (sex, a single region) makes
# blocks too big: at 100,000 records "same name sound + same sex" made 93% of all candidate pairs.
MAX_COARSE_SHARE = 0.2


def blocking_plans(
    fields: list[FieldType], coarse_shares: dict[str, float] | None = None
) -> list[BlockingPlan]:
    keyed = [(f.name, key) for f in fields for key in f.blocking_keys()]
    if coarse_shares is not None:
        keyed = [
            (name, key)
            for name, key in keyed
            if key.strength is not Strength.COARSE
            or coarse_shares.get(key.column, 1.0) <= MAX_COARSE_SHARE
        ]
    alone = (Strength.IDENTIFIER, Strength.STRONG)
    plans = [
        BlockingPlan((key,), frozenset({name})) for name, key in keyed if key.strength in alone
    ]
    weak = [(name, key) for name, key in keyed if key.strength not in alone]
    has_medium = any(key.strength is Strength.MEDIUM for _, key in weak)
    for (name_a, key_a), (name_b, key_b) in combinations(weak, 2):
        if name_a == name_b:
            continue
        if has_medium and Strength.MEDIUM not in (key_a.strength, key_b.strength):
            continue
        plans.append(BlockingPlan((key_a, key_b), frozenset({name_a, name_b})))
    return plans


def tighten(
    plans: list[BlockingPlan], count: Callable[[BlockingPlan], int], budget: int
) -> tuple[list[BlockingPlan], list[str]]:
    """Replace each rule that makes more than `budget` candidate pairs with narrower ones.

    A rule is narrowed by adding a coarse key from another field (name + birth year + village)
    or by using a key's finer form (name + full birth date; all name sounds alike + birth year),
    which still find people whose village differs or is blank. Narrower rules still over budget
    are left out.
    """
    coarse = {
        key: _field_of(key)
        for plan in plans
        for key in plan.keys
        if key.strength is Strength.COARSE
    }
    kept: dict[tuple[BlockingKey, ...], BlockingPlan] = {}
    problems = []
    for plan in plans:
        if count(plan) <= budget:
            kept.setdefault(plan.keys, plan)
            continue
        narrower = [
            BlockingPlan((*plan.keys, key), plan.field_names | {name})
            for key, name in coarse.items()
            if name not in plan.field_names
        ]
        narrower += [
            BlockingPlan(tuple(_finer(k) if k is key else k for k in plan.keys), plan.field_names)
            for key in plan.keys
            if key.finer or key.array_column
        ]
        fitting = [p for p in narrower if count(p) <= budget]
        for p in fitting:
            kept.setdefault(p.keys, p)
        rule = " + ".join(sorted(plan.field_names))
        problems.append(
            f"matching on {rule} alone made too many candidate pairs, so it was narrowed"
            if fitting
            else f"matching on {rule} made too many candidate pairs and was left out"
        )
    return list(kept.values()), problems


def _field_of(key: BlockingKey) -> str:
    return key.column.rsplit("__", 1)[0]


def _finer(key: BlockingKey) -> BlockingKey:
    # An exploded key (any shared name sound) narrows to its whole value (all sounds alike).
    if key.array_column:
        return BlockingKey(key.column, key.strength)
    return BlockingKey(key.finer, key.strength)


def strongest_level_weights(model: dict) -> dict[str, float]:
    weights = {}
    for comparison in model["comparisons"]:
        strongest = next(
            level for level in comparison["comparison_levels"] if not level.get("is_null_level")
        )
        m, u = strongest.get("m_probability"), strongest.get("u_probability")
        if m and u:
            weights[comparison["output_column_name"]] = round(math.log2(m / u), 2)
    return weights


# Below this many pairs a rule teaches expectation maximisation nothing, and with none at all Splink
# refuses to run: a register where nobody shares an ID number, or one just after its duplicates
# were merged.
MIN_TRAINING_PAIRS = 10
STANDARD_WEIGHTS_PROBLEM = (
    "too few records agreed on any field to learn from, so standard weights were used"
)


def train(
    linker: Linker,
    plans: list[BlockingPlan],
    field_names: set[str],
    seed: int,
    count: Callable[[BlockingPlan], int],
) -> list[str]:
    plans = [plan for plan in plans if count(plan) >= MIN_TRAINING_PAIRS]
    deterministic = _deterministic_rules(plans)
    if deterministic:
        # These rules miss any match with a typo in a key: on the synthetic benchmark they find 47%.
        linker.training.estimate_probability_two_random_records_match(deterministic, recall=0.5)
    linker.training.estimate_u_using_random_sampling(max_pairs=2e6, seed=seed)
    untrained = set(field_names)
    remaining = list(plans)
    while untrained and remaining:
        useful = [plan for plan in remaining if untrained - plan.field_names]
        if not useful:
            break
        plan = min(useful, key=lambda p: (_training_rank(p), -len(untrained - p.field_names)))
        linker.training.estimate_parameters_using_expectation_maximisation(plan.training_rule())
        untrained &= plan.field_names
        remaining.remove(plan)
    return [] if plans else [STANDARD_WEIGHTS_PROBLEM]


def _deterministic_rules(plans: list[BlockingPlan]) -> list[BlockingRuleCreator]:
    keys = list(dict.fromkeys(key for plan in plans for key in plan.keys))
    coarse = [key.column for key in keys if key.strength is Strength.COARSE]
    rules = [block_on(key.column) for key in keys if key.strength is Strength.IDENTIFIER]
    rules += [block_on(key.column, *coarse) for key in keys if key.strength is Strength.STRONG]
    return rules


def _training_rank(plan: BlockingPlan) -> int:
    strengths = {key.strength for key in plan.keys}
    if Strength.IDENTIFIER in strengths:
        return 0
    if Strength.MEDIUM in strengths:
        return 1
    return 2


def explain(predictions: pd.DataFrame, comparisons: dict[str, Comparison]) -> pd.DataFrame:
    pairs = pd.DataFrame(
        {
            "id_l": predictions[f"{UNIQUE_ID}_l"].astype(str),
            "id_r": predictions[f"{UNIQUE_ID}_r"].astype(str),
            "probability": predictions["match_probability"],
            "weight": predictions["match_weight"],
        }
    )
    for name, comparison in comparisons.items():
        pairs[f"{name}__level"] = predictions[f"gamma_{name}"].map(comparison.label)
        tf_adjustment = predictions.get(f"mw_tf_adj_{name}", 0)
        pairs[f"{name}__weight"] = predictions[f"mw_{name}"] + tf_adjustment
    return pairs.drop_duplicates(["id_l", "id_r"]).reset_index(drop=True)
