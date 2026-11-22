from __future__ import annotations

from collections.abc import Callable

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


def build_fields(specs: tuple[FieldSpec, ...]) -> list[FieldType]:
    fields = []
    for spec in specs:
        factory = _FIELD_TYPES.get(spec.type)
        if factory is None:
            raise ConfigError(
                f"field '{spec.name}' has unknown type '{spec.type}'; "
                f"known types: {', '.join(sorted(_FIELD_TYPES))}"
            )
        fields.append(factory(spec))
    return fields


__all__ = [
    "BlockingKey",
    "Comparison",
    "FieldType",
    "Strength",
    "build_fields",
    "register_field_type",
]
