"""`kinlink link --profile …`: records in, pairs and progress events out, nothing kept.

The streams follow docs/cli-contract.md.
"""

from __future__ import annotations

import json
import shutil
import signal
import sys
import tempfile
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import duckdb
import pandas as pd
import yaml

from kinlink import __version__
from kinlink.batched import limits_for, link_in_parts, parse_memory
from kinlink.config import ConfigError, Thresholds, parse_fields
from kinlink.fields import Comparison, build_fields

CONTRACT = 1
SOURCE = "source"
MISSING = "missing"
READ_CHUNK = 10_000


@dataclass(frozen=True)
class StreamOptions:
    profile: Path
    input: str
    output: str
    events: str | None
    threshold: float
    auto_match: float
    memory_limit: str | None
    threads: int | None
    temp_dir: str | None


class _Events:
    def __init__(self, stream: IO[str] | None):
        self._stream = stream

    def __call__(self, name: str, **values: Any) -> None:
        if self._stream is not None:
            self._stream.write(json.dumps({"event": name, **values}) + "\n")
            self._stream.flush()


class _CancelledError(Exception):
    pass


def run(options: StreamOptions) -> int:
    started = time.monotonic()
    with ExitStack() as files:
        events = _Events(_open_events(options.events, files))
        events("started", contract=CONTRACT, version=__version__)
        spill = Path(tempfile.mkdtemp(prefix="kinlink-", dir=options.temp_dir))
        previous = signal.signal(signal.SIGTERM, _cancel)
        try:
            return _link(options, events, spill, files, started)
        except (ConfigError, ValueError, KeyError) as error:
            events("error", code=1, message=str(error))
            return 1
        except _CancelledError:
            events("error", code=3, message="cancelled")
            return 3
        except Exception as error:
            memory = _out_of_memory(error)
            if memory is not None:
                events("error", code=2, message=f"out of memory: {memory}")
                return 2
            events("error", code=3, message=f"failed: {error}")
            return 3
        finally:
            signal.signal(signal.SIGTERM, previous)
            shutil.rmtree(spill, ignore_errors=True)


def _out_of_memory(error: BaseException | None) -> BaseException | None:
    # Splink wraps DuckDB's error in its own exception, with the SQL in the message.
    while error is not None:
        if isinstance(error, (duckdb.OutOfMemoryException, MemoryError)):
            return error
        error = error.__cause__
    return None


def _cancel(_signal: int, _frame: object) -> None:
    raise _CancelledError


def _link(
    options: StreamOptions, events: _Events, spill: Path, files: ExitStack, started: float
) -> int:
    fields = build_fields(parse_fields(_load_profile(options.profile).get("fields")))
    records, problems = _read(options.input, files, events)
    needed = sorted({column for f in fields for column in f.source_columns} - set(records))
    if needed:
        raise ConfigError(f"input is missing columns: {', '.join(needed)}")

    id_column = records.columns[0]
    existing: frozenset[str] = frozenset()
    if SOURCE in records:
        existing = frozenset(records.loc[records[SOURCE] == "existing", id_column].astype(str))
        records = records.drop(columns=[SOURCE])
    config = {"temp_directory": str(spill / "spill")}
    if options.memory_limit:
        config["memory_limit"] = options.memory_limit
    if options.threads:
        config["threads"] = str(options.threads)

    pairs_per_part, records_per_part = limits_for(parse_memory(options.memory_limit))
    result = link_in_parts(
        fields,
        records,
        id_column,
        Thresholds(auto_match=options.auto_match, review=options.threshold),
        work_dir=spill,
        existing=existing,
        duckdb_config=config,
        on_event=events,
        pairs_per_part=pairs_per_part,
        records_per_part=records_per_part,
    )
    total = len(records)
    del records
    problems += result.problems
    comparisons = {f.name: f.comparison() for f in fields}
    out = sys.stdout if options.output == "-" else files.enter_context(_open_write(options.output))
    written = auto = 0
    for part in result.pairs():
        for row in part.to_dict("records"):
            a, b = sorted((str(row["id_l"]), str(row["id_r"])))
            band = "auto" if row["probability"] >= options.auto_match else "review"
            line = {
                "a": a,
                "b": b,
                "probability": round(float(row["probability"]), 4),
                "band": band,
                "fields": {
                    name: _reason(row[f"{name}__level"], c) for name, c in comparisons.items()
                },
            }
            out.write(json.dumps(line) + "\n")
            written += 1
            auto += band == "auto"
        out.flush()
    events(
        "done",
        records=total,
        pairs=written,
        auto=auto,
        review=written - auto,
        seconds=round(time.monotonic() - started, 2),
        problems=problems,
    )
    return 0


def _read(source: str, files: ExitStack, events: _Events) -> tuple[pd.DataFrame, list[str]]:
    handle = sys.stdin if source == "-" else files.enter_context(_open_read(source))
    chunks, count = [], 0
    reader = pd.read_csv(handle, dtype=str, keep_default_na=False, chunksize=READ_CHUNK)
    for chunk in reader:
        chunks.append(chunk)
        count += len(chunk)
        events("reading", records=count)
    if not chunks:
        raise ConfigError("input has no records")
    records = pd.concat(chunks, ignore_index=True)
    id_column = records.columns[0]
    problems = []
    blank = records[id_column].str.strip() == ""
    if blank.any():
        problems.append(f"{int(blank.sum())} record(s) without {id_column}, skipped")
    records = records[~blank]
    repeated = records[id_column].duplicated(keep="last")
    if repeated.any():
        problems.append(f"{int(repeated.sum())} repeated {id_column} value(s), kept the last")
    records = records[~repeated].replace("", None).reset_index(drop=True)
    return records, problems


def _reason(level: str, comparison: Comparison) -> dict[str, Any]:
    if level == "missing":
        return {"level": level, "code": MISSING, "similarity": None}
    index = comparison.labels.index(level)
    return {
        "level": level,
        "code": comparison.codes[index],
        "similarity": round(index / (len(comparison.labels) - 1), 3),
    }


def _load_profile(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"cannot read profile {path}: {error}") from error
    profile = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    if not isinstance(profile, dict):
        raise ConfigError("profile must be an object with a 'fields' list")
    return profile


def _open_events(target: str | None, files: ExitStack) -> IO[str] | None:
    if target is None:
        return None
    if target == "stderr":
        return sys.stderr
    return files.enter_context(_open_write(target))


def _open_read(path: str) -> IO[str]:
    return Path(path).open(encoding="utf-8", newline="")


def _open_write(path: str) -> IO[str]:
    return Path(path).open("w", encoding="utf-8")
