from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

import yaml

from kinlink.config import ConfigError


@dataclass(frozen=True)
class NameRules:
    variants: dict[str, str]
    honorifics: frozenset[str]

    def canonical(self, token: str) -> str:
        return self.variants.get(token, token)


def available_languages() -> list[str]:
    return sorted(
        entry.name.removesuffix(".yaml")
        for entry in resources.files(__package__).iterdir()
        if entry.name.endswith(".yaml") and entry.name != "base.yaml"
    )


def load_name_rules(languages: list[str]) -> NameRules:
    unknown = sorted(set(languages) - set(available_languages()))
    if unknown:
        raise ConfigError(
            f"no name rules for {', '.join(unknown)}; available: {', '.join(available_languages())}"
        )
    variants: dict[str, str] = {}
    honorifics: set[str] = set()
    for language in ["base", *languages]:
        table = yaml.safe_load(
            resources.files(__package__).joinpath(f"{language}.yaml").read_text("utf-8")
        )
        honorifics.update(table.get("honorifics") or [])
        for canonical, spellings in (table.get("variants") or {}).items():
            for spelling in [canonical, *spellings]:
                existing = variants.setdefault(spelling, canonical)
                if existing != canonical:
                    raise ConfigError(
                        f"'{spelling}' maps to both '{existing}' and '{canonical}' "
                        f"in languages {', '.join(languages)}"
                    )
    return NameRules(variants, frozenset(honorifics))
