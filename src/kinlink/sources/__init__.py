from __future__ import annotations

from importlib import import_module
from typing import Any

from kinlink.config import ConfigError, SourceSpec
from kinlink.sources.base import FILE_COLUMN, Source, SourceData, SourceError
from kinlink.sources.csv_source import CsvSource
from kinlink.sources.uploads import UploadStore


def build_source(spec: SourceSpec, uploads: UploadStore) -> Source:
    options = spec.options
    if spec.type == "csv":
        _allow(options, {"path"})
        return CsvSource(options.get("path"), uploads)
    if spec.type == "mysql":
        _allow(options, {"url", "table", "query"})
        if bool(options.get("table")) == bool(options.get("query")):
            raise ConfigError("mysql source needs either 'table' or 'query'")
        mysql_source = _driver("kinlink.sources.mysql_source", "mysql")
        return mysql_source.MySqlSource(
            _need(options, "url"), options.get("table"), options.get("query")
        )
    if spec.type == "mongodb":
        _allow(options, {"uri", "database", "collection", "filter"})
        mongo_source = _driver("kinlink.sources.mongo_source", "mongodb")
        return mongo_source.MongoSource(
            _need(options, "uri"),
            _need(options, "database"),
            _need(options, "collection"),
            dict(options.get("filter") or {}),
        )
    raise ConfigError(f"unknown source type '{spec.type}'; use csv, mysql or mongodb")


def _driver(module: str, extra: str) -> Any:
    # Database drivers are optional so the CSV-only install stays small and runs on more platforms.
    try:
        return import_module(module)
    except ImportError as error:
        raise ConfigError(
            f"the {extra} source needs its driver: pip install 'kinlink[{extra}]'"
        ) from error


def _allow(options: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(options) - allowed)
    if unknown:
        raise ConfigError(f"source has unknown options: {', '.join(unknown)}")


def _need(options: dict[str, Any], key: str) -> str:
    if not options.get(key):
        raise ConfigError(f"source needs '{key}'")
    return str(options[key])


__all__ = ["FILE_COLUMN", "Source", "SourceData", "SourceError", "UploadStore", "build_source"]
