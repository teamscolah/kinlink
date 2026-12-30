from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pandas as pd
import splink.comparison_level_library as cll

from kinlink.config import FieldSpec
from kinlink.fields.base import (
    BlockingKey,
    Comparison,
    Strength,
    build_comparison,
    joined_text,
    take_options,
)
from kinlink.rules import NameRules, load_name_rules

_SPELLING_RULES = [
    (re.compile(pattern), replacement)
    for pattern, replacement in [
        (r"ph", "f"),
        (r"ck", "k"),
        (r"c(?=[eiy])", "s"),
        (r"[cq]", "k"),
        (r"x", "ks"),
        (r"dz", "z"),
        (r"dj", "j"),
        (r"h$", ""),
        (r"([a-z])\1+", r"\1"),
    ]
]


_BANGLA_SAME_SOUND = str.maketrans("ষসণযঙঈঊৎ", "শশনজংইউত", "ঃঁ")
_BANGLA_INNER_VOWELS = re.compile(r"[\u0985-\u0994\u09be-\u09cd\u09d7]|\u09af\u09bc")


def _bangla_phonetic_key(token: str) -> str:
    token = re.sub(r"[ডঢ]\u09bc", "র", token)
    skeleton = _BANGLA_INNER_VOWELS.sub("", token[1:])
    key = (token[0] + skeleton).translate(_BANGLA_SAME_SOUND)
    return re.sub(r"(.)\1+", r"\1", key)


def phonetic_key(token: str) -> str:
    if re.match(r"[\u0980-\u09ff]", token):
        return _bangla_phonetic_key(token)
    for pattern, replacement in _SPELLING_RULES:
        token = pattern.sub(replacement, token)
    if not token:
        return token
    skeleton = re.sub(r"[aeiouwyh]", "", token[1:])
    return re.sub(r"([a-z])\1+", r"\1", token[0] + skeleton)


def _kept(char: str) -> bool:
    if char.isascii():
        return True
    # Latin letters outside a-z were always dropped, and stored benchmarks and rules rely on it.
    return unicodedata.category(char)[0] in "LM" and not unicodedata.name(char, "").startswith(
        ("LATIN", "COMBINING")
    )


def name_tokens(text: str, rules: NameRules) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text).lower()
    plain = unicodedata.normalize("NFC", "".join(filter(_kept, decomposed)))
    words = re.findall(r"[a-z\u0080-\U0010ffff]+", plain)
    canonical = {rules.canonical(word) for word in words if word not in rules.honorifics}
    return sorted(word for word in canonical if len(word) > 1)


@dataclass(frozen=True)
class PersonName:
    name: str
    source_columns: tuple[str, ...]
    rules: NameRules

    @classmethod
    def from_spec(cls, spec: FieldSpec) -> PersonName:
        options = take_options(spec, {"languages": []})
        return cls(spec.name, spec.columns, load_name_rules(list(options["languages"])))

    @property
    def _tokens(self) -> str:
        return f"{self.name}__tokens"

    @property
    def _token_list(self) -> str:
        return f"{self.name}__token_list"

    @property
    def _phonetic(self) -> str:
        return f"{self.name}__phonetic"

    @property
    def _phonetic_list(self) -> str:
        return f"{self.name}__phonetic_list"

    def standardise(self, records: pd.DataFrame) -> pd.DataFrame:
        tokens = joined_text(records, self.source_columns).map(
            lambda text: name_tokens(text, self.rules)
        )
        phonetic = tokens.map(lambda words: sorted({phonetic_key(word) for word in words}))
        return pd.DataFrame(
            {
                self._tokens: tokens.map(lambda words: " ".join(words) or None),
                self._token_list: tokens.map(lambda words: words or None),
                self._phonetic: phonetic.map(lambda keys: " ".join(keys) or None),
                self._phonetic_list: phonetic.map(lambda keys: keys or None),
            },
            index=records.index,
        )

    def comparison(self) -> Comparison:
        contains = (
            f"(list_has_all({self._token_list}_l, {self._token_list}_r) "
            f"OR list_has_all({self._token_list}_r, {self._token_list}_l))"
        )
        return build_comparison(
            self.name,
            "person_name",
            self._tokens,
            [
                (
                    cll.ExactMatchLevel(self._tokens, term_frequency_adjustments=True),
                    "same name",
                    "same_name",
                ),
                (cll.ExactMatchLevel(self._phonetic), "sounds the same", "sounds_same"),
                (cll.CustomLevel(contains), "one name contains the other", "contains"),
                (cll.JaroWinklerLevel(self._tokens, 0.92), "very similar", "very_similar"),
                (cll.JaroWinklerLevel(self._tokens, 0.80), "similar", "similar"),
            ],
        )

    def blocking_keys(self) -> list[BlockingKey]:
        return [BlockingKey(self._phonetic, Strength.MEDIUM, array_column=self._phonetic_list)]
