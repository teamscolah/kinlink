from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_ENV_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class FieldSpec:
    name: str
    type: str
    columns: tuple[str, ...]
    options: dict[str, Any]


@dataclass(frozen=True)
class SourceSpec:
    type: str
    id_column: str
    options: dict[str, Any]


@dataclass(frozen=True)
class Thresholds:
    auto_match: float
    review: float


@dataclass(frozen=True)
class Project:
    name: str
    source: SourceSpec
    fields: tuple[FieldSpec, ...]
    thresholds: Thresholds
    data_dir: Path
    memory_limit: str | None = None
    threads: int | None = None

    @property
    def columns(self) -> list[str]:
        return list(dict.fromkeys(column for spec in self.fields for column in spec.columns))


def load_project(path: str | Path) -> Project:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must contain a mapping")
    return parse_project(_expand_env(raw), base_dir=path.parent)


def parse_project(raw: dict[str, Any], base_dir: Path) -> Project:
    name = _required(raw, "project", "the project")
    return Project(
        name=str(name),
        source=_parse_source(_required(raw, "source", "the project"), base_dir),
        fields=parse_fields(_required(raw, "fields", "the project")),
        thresholds=_parse_thresholds(raw.get("decide", {})),
        data_dir=_resolve(base_dir, raw.get("data_dir", ".kinlink")),
        memory_limit=None if raw.get("memory_limit") is None else str(raw["memory_limit"]),
        threads=None if raw.get("threads") is None else int(raw["threads"]),
    )


def _parse_source(raw: Any, base_dir: Path) -> SourceSpec:
    if not isinstance(raw, dict):
        raise ConfigError("source must be a mapping")
    options = {k: v for k, v in raw.items() if k not in ("type", "id")}
    if "path" in options:
        options["path"] = str(_resolve(base_dir, options["path"]))
    return SourceSpec(
        type=str(_required(raw, "type", "source")),
        id_column=str(_required(raw, "id", "source")),
        options=options,
    )


def parse_fields(raw: Any) -> tuple[FieldSpec, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("fields must be a non-empty list")
    specs = []
    for item in raw:
        if not isinstance(item, dict):
            raise ConfigError("each field must be a mapping")
        name = str(_required(item, "name", "a field"))
        columns = _required(item, "from", f"field '{name}'")
        columns = (columns,) if isinstance(columns, str) else tuple(str(c) for c in columns)
        options = {k: v for k, v in item.items() if k not in ("name", "type", "from")}
        specs.append(
            FieldSpec(name, str(_required(item, "type", f"field '{name}'")), columns, options)
        )
    names = [spec.name for spec in specs]
    if len(set(names)) != len(names):
        raise ConfigError("field names must be unique")
    return tuple(specs)


def _parse_thresholds(raw: Any) -> Thresholds:
    thresholds = Thresholds(
        auto_match=float(raw.get("auto_match", 0.99)),
        review=float(raw.get("review", 0.80)),
    )
    if not 0 < thresholds.review <= thresholds.auto_match <= 1:
        raise ConfigError("decide needs 0 < review <= auto_match <= 1")
    return thresholds


def _required(raw: dict[str, Any], key: str, owner: str) -> Any:
    if raw.get(key) in (None, "", []):
        raise ConfigError(f"{owner} needs '{key}'")
    return raw[key]


def _resolve(base_dir: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base_dir / path).resolve()


def _expand_env(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    if isinstance(value, str):
        return _ENV_VAR.sub(_env_value, value)
    return value


def _env_value(match: re.Match[str]) -> str:
    name = match.group(1)
    if name not in os.environ:
        raise ConfigError(f"environment variable {name} is not set")
    return os.environ[name]
