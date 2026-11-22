from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pandas as pd

from kinlink.config import ConfigError, FieldSpec
from kinlink.fields.base import BlockingKey, Comparison, FieldType, Strength
from kinlink.fields.birth_date import BirthDate
from kinlink.fields.category import Category
from kinlink.fields.identifier import Identifier
from kinlink.fields.person_name import PersonName
from kinlink.fields.phone import Phone

FieldFactory = Callable[[FieldSpec], FieldType]

_FIELD_TYPES: dict[str, FieldFactory] = {
    "person_name": PersonName.from_spec,
    "birth_date": BirthDate.from_spec,
    "phone": Phone.from_spec,
    "category": Category.from_spec,
    "identifier": Identifier.from_spec,
}


def register_field_type(type_name: str, factory: FieldFactory) -> None:
    _FIELD_TYPES[type_name] = factory


class _ExactMatch:
    def __init__(self, field: FieldType):
        self._field = field
        self.name = field.name
        self.source_columns = field.source_columns
        self.needs_population = getattr(field, "needs_population", False)

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame:
        return self._field.standardise(records)

    def comparison(self) -> Comparison:
        return self._field.comparison().exact_only()

    def blocking_keys(self) -> list[BlockingKey]:
        return self._field.blocking_keys()


def build_fields(specs: tuple[FieldSpec, ...]) -> list[FieldType]:
    fields = []
    for spec in specs:
        factory = _FIELD_TYPES.get(spec.type)
        if factory is None:
            raise ConfigError(
                f"field '{spec.name}' has unknown type '{spec.type}'; "
                f"known types: {', '.join(sorted(_FIELD_TYPES))}"
            )
        options = dict(spec.options)
        match = options.pop("match", "levels")
        if match not in ("levels", "exact"):
            raise ConfigError(f"field '{spec.name}': match must be 'levels' or 'exact'")
        built = factory(replace(spec, options=options))
        fields.append(_ExactMatch(built) if match == "exact" else built)
    return fields


__all__ = [
    "BlockingKey",
    "Comparison",
    "FieldType",
    "Strength",
    "build_fields",
    "register_field_type",
]
