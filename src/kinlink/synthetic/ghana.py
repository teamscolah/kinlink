from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from importlib import resources
from typing import Any

import pandas as pd
import yaml

from kinlink.rules import load_name_rules

COLUMNS = [
    "record_id",
    "programme",
    "first_name",
    "other_names",
    "surname",
    "sex",
    "date_of_birth",
    "age",
    "phone",
    "ghana_card",
    "region",
    "district",
    "village",
    "true_person_id",
]


@dataclass(frozen=True)
class Place:
    region: str
    district: str
    village: str


@dataclass(frozen=True)
class Person:
    person_id: int
    sex: str
    first: str
    other: str | None
    surname: str
    born: date
    phone: str | None
    card: str | None
    place: Place


@dataclass(frozen=True)
class Programme:
    code: str
    name: str
    date_format: str
    phone_style: str
    name_case: str


def generate(people: int, seed: int = 7, as_of: date | None = None) -> pd.DataFrame:
    data = yaml.safe_load(resources.files(__package__).joinpath("ghana.yaml").read_text())
    return _Generator(random.Random(seed), as_of or date.today(), data).records(people)


class _Generator:
    def __init__(self, rng: random.Random, as_of: date, data: dict[str, Any]):
        self._rng = rng
        self._as_of = as_of
        self._data = data
        self._programmes = [Programme(**p) for p in data["programmes"]]
        self._spellings: dict[str, list[str]] = defaultdict(list)
        for spelling, canonical in load_name_rules(["ak", "ha", "en"]).variants.items():
            if spelling != canonical:
                self._spellings[canonical].append(spelling)
                self._spellings[spelling].append(canonical)

    def records(self, people: int) -> pd.DataFrame:
        counters: dict[str, int] = defaultdict(int)
        rows = []
        for person in self._people(people):
            copies = self._rng.choices([1, 2, 3], weights=[70, 22, 8])[0]
            for index, programme in enumerate(self._rng.sample(self._programmes, copies)):
                counters[programme.code] += 1
                record_id = f"{programme.code}-{counters[programme.code]:06d}"
                rows.append(self._record(record_id, person, programme, duplicate=index > 0))
        self._rng.shuffle(rows)
        return pd.DataFrame(rows, columns=COLUMNS, dtype=object)

    def _people(self, count: int) -> list[Person]:
        people: list[Person] = []
        while len(people) < count:
            people.extend(self._household(len(people)))
        return people[:count]

    def _household(self, next_id: int) -> list[Person]:
        rng = self._rng
        place_data = rng.choice(self._data["places"])
        place = Place(
            place_data["region"], place_data["district"], rng.choice(place_data["villages"])
        )
        group = rng.choices(list(place_data["peoples"]), weights=place_data["peoples"].values())[0]
        surname = rng.choice(self._data["peoples"][group]["surnames"])
        home_phone = self._new_phone()
        size = rng.choices([1, 2, 3, 4, 5, 6], weights=[15, 20, 22, 20, 13, 10])[0]
        ages = [rng.randint(22, 75)]
        if size > 1 and rng.random() < 0.6:
            ages.append(max(18, ages[0] + rng.randint(-8, 4)))
        ages += [rng.randint(0, 17) for _ in range(size - len(ages))]
        members = []
        used_names: set[tuple[str, str | None]] = set()
        for position, age in enumerate(ages):
            sex = rng.choice("MF") if position != 1 else ("F" if rng.random() < 0.9 else "M")
            adult = age >= 18
            own_surname = position == 1 and rng.random() < 0.4
            born = self._as_of - timedelta(days=age * 365 + rng.randint(0, 364))
            first, other = self._given_names(group, sex, born)
            while (first, other) in used_names:
                other = rng.choice(
                    self._data["christian_names"]["male" if sex == "M" else "female"]
                )
            used_names.add((first, other))
            members.append(
                Person(
                    person_id=next_id + position + 1,
                    sex=sex,
                    first=first,
                    other=other,
                    surname=rng.choice(self._data["peoples"][group]["surnames"])
                    if own_surname
                    else surname,
                    born=born,
                    phone=self._new_phone() if adult and rng.random() < 0.4 else home_phone,
                    card=self._new_card() if rng.random() < (0.5 if adult else 0.1) else None,
                    place=place,
                )
            )
        return members

    def _given_names(self, group: str, sex: str, born: date) -> tuple[str, str | None]:
        rng = self._rng
        sex_key = "male" if sex == "M" else "female"
        christian = rng.choice(self._data["christian_names"][sex_key])
        people = self._data["peoples"][group]
        if "day_names" in people:
            day_name = people["day_names"][sex_key][(born.weekday() + 1) % 7]
            if rng.random() < 0.6:
                return day_name, christian if rng.random() < 0.3 else None
            return christian, day_name
        given = rng.choice(people["given"][sex_key])
        if group == "ga" and rng.random() < 0.4:
            return christian, given
        if group != "northern" or rng.random() > 0.25:
            return given, None
        second = rng.choice(people["given"][sex_key])
        return given, second if second != given else None

    def _record(
        self, record_id: str, person: Person, programme: Programme, duplicate: bool
    ) -> list[object]:
        rng = self._rng
        scale = 1.0 if duplicate else 0.5
        first, other, surname = self._names(person, scale)
        date_of_birth, age = self._birth(person.born, programme, scale)
        village: str | None = person.place.village
        if rng.random() < 0.08 * scale:
            village = None
        elif rng.random() < 0.15:
            village = rng.choice([village.upper(), village.lower(), f" {village} "])
        return [
            record_id,
            programme.name,
            _case(first, programme.name_case, rng),
            _case(other, programme.name_case, rng),
            _case(surname, programme.name_case, rng),
            person.sex if rng.random() > 0.01 else ("F" if person.sex == "M" else "M"),
            date_of_birth,
            age,
            self._phone(person.phone, programme, scale),
            self._card(person.card, scale),
            person.place.region,
            person.place.district,
            village,
            person.person_id,
        ]

    def _names(self, person: Person, scale: float) -> tuple[str, str | None, str]:
        rng = self._rng
        first, other, surname = person.first, person.other, person.surname
        if rng.random() < 0.2 * scale:
            first = self._respell(first)
        if rng.random() < 0.1 * scale:
            surname = _typo(surname, rng)
        if other and rng.random() < 0.3 * scale:
            other = None
        if rng.random() < 0.1 * scale:
            first, surname = surname, first
        return first, other, surname

    def _respell(self, name: str) -> str:
        words = name.split()
        options = [i for i, word in enumerate(words) if self._spellings.get(word.lower())]
        if not options:
            return _typo(name, self._rng)
        index = self._rng.choice(options)
        words[index] = self._rng.choice(self._spellings[words[index].lower()]).title()
        return " ".join(words)

    def _birth(
        self, born: date, programme: Programme, scale: float
    ) -> tuple[str | None, str | None]:
        rng = self._rng
        roll = rng.random()
        if roll < 0.12 * scale:
            return date(born.year, 1, 1).strftime(programme.date_format), None
        if roll < 0.20 * scale:
            age = (self._as_of - born).days // 365 + rng.choice([0, 0, 0, -1, 1])
            return None, str(max(age, 0))
        if roll < 0.26 * scale:
            shifted = born.replace(year=born.year + rng.choice([-1, 1]), day=min(born.day, 28))
            return shifted.strftime(programme.date_format), None
        if roll < 0.30 * scale and born.day <= 12 and born.day != born.month:
            return born.replace(month=born.day, day=born.month).strftime(
                programme.date_format
            ), None
        if roll < 0.33 * scale:
            return None, None
        return born.strftime(programme.date_format), None

    def _phone(self, national: str | None, programme: Programme, scale: float) -> str | None:
        rng = self._rng
        roll = rng.random()
        if national is None or roll < 0.15 * scale:
            return None
        if roll < 0.22 * scale:
            national = self._new_phone()
        if programme.phone_style == "local":
            return f"0{national}"
        if programme.phone_style == "international":
            return f"+233 {national[:2]} {national[2:5]} {national[5:]}"
        if rng.random() < 0.15:
            return f"{int('233' + national):.5E}"
        return f"233{national}"

    def _card(self, card: str | None, scale: float) -> str | None:
        rng = self._rng
        if card is None or rng.random() < 0.4:
            return None
        if rng.random() < 0.03 * scale:
            digits = list(card)
            position = rng.randint(4, 12)
            digits[position] = str((int(digits[position]) + 1) % 10)
            return "".join(digits)
        return card

    def _new_phone(self) -> str:
        prefix = self._rng.choice(self._data["phone_prefixes"])
        return f"{prefix}{self._rng.randint(0, 9_999_999):07d}"

    def _new_card(self) -> str:
        return f"GHA-{self._rng.randint(0, 999_999_999):09d}-{self._rng.randint(0, 9)}"


def _typo(word: str, rng: random.Random) -> str:
    if len(word) < 4:
        return word
    position = rng.randint(1, len(word) - 2)
    kind = rng.choice(["drop", "double", "swap", "replace"])
    if kind == "drop":
        return word[:position] + word[position + 1 :]
    if kind == "double":
        return word[:position] + word[position] + word[position:]
    if kind == "swap":
        return word[:position] + word[position + 1] + word[position] + word[position + 2 :]
    return word[:position] + rng.choice("aeiou") + word[position + 1 :]


def _case(value: str | None, style: str, rng: random.Random) -> str | None:
    if value is None:
        return None
    if style == "upper":
        return value.upper()
    if style == "mixed":
        return rng.choice([value.title(), value.lower()])
    return value.title()
