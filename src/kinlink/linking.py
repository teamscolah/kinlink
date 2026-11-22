from __future__ import annotations

import logging
from dataclasses import dataclass
from itertools import combinations
from typing import TYPE_CHECKING

import pandas as pd
from splink import DuckDBAPI, Linker, SettingsCreator, block_on

from kinlink.config import Thresholds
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


@dataclass(frozen=True)
class LinkResult:
    pairs: pd.DataFrame
    clusters: pd.DataFrame


def standardise(fields: list[FieldType], records: pd.DataFrame, id_column: str) -> pd.DataFrame:
    parts = [record_field.standardise(records) for record_field in fields]
    return pd.concat([records[[id_column]].rename(columns={id_column: UNIQUE_ID}), *parts], axis=1)


def blocking_plans(fields: list[FieldType]) -> list[BlockingPlan]:
    keyed = [(f.name, key) for f in fields for key in f.blocking_keys()]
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


def link(
    fields: list[FieldType],
    records: pd.DataFrame,
    id_column: str,
    thresholds: Thresholds,
    seed: int = 7,
) -> LinkResult:
    plans = blocking_plans(fields)
    if not plans:
        raise ValueError("the fields give no way to find candidate pairs; add a name, phone or id")
    comparisons = {record_field.name: record_field.comparison() for record_field in fields}
    settings = SettingsCreator(
        link_type="dedupe_only",
        comparisons=[comparison.splink for comparison in comparisons.values()],
        blocking_rules_to_generate_predictions=[plan.rule() for plan in plans],
        retain_matching_columns=True,
        retain_intermediate_calculation_columns=True,
    )
    linker = Linker(
        DuckDBAPI().register(standardise(fields, records, id_column)),
        settings,
        log_level=logging.ERROR,
    )
    _train(linker, plans, set(comparisons), seed)
    predictions = linker.inference.predict(threshold_match_probability=thresholds.review)
    clusters = linker.clustering.cluster_pairwise_predictions_at_threshold(
        predictions, threshold_match_probability=thresholds.review
    )
    return LinkResult(
        pairs=_explain(predictions.as_pandas_dataframe(), comparisons),
        clusters=clusters.as_pandas_dataframe()[[UNIQUE_ID, "cluster_id"]].rename(
            columns={UNIQUE_ID: "record_id"}
        ),
    )


def _train(linker: Linker, plans: list[BlockingPlan], field_names: set[str], seed: int) -> None:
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


def _explain(predictions: pd.DataFrame, comparisons: dict[str, Comparison]) -> pd.DataFrame:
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
