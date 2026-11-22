#!/usr/bin/env python3
"""Stand-in for `kinlink link` that follows docs/cli-contract.md with a trivial matcher.

Programs that run Kinlink can test against this before Kinlink 0.2 exists. It pairs records whose
values are identical (after trimming and lowercasing) in an `identifier` or `phone` field, or in
every `person_name` column. It uses only the standard library.

Test hooks, read from the environment:
  KINLINK_FAKE_EXIT=1|2|3   fail with that exit code after reading the input
  KINLINK_FAKE_SLEEP=<s>    sleep before comparing, to test time limits
"""

import argparse
import csv
import io
import json
import os
import sys
import time
from itertools import combinations
from pathlib import Path

LEVELS = {
    "identifier": ("same", "identifier.same"),
    "phone": ("same number", "phone.same_number"),
    "person_name": ("same name", "person_name.same_name"),
}


def event(stream, name, **values):
    if stream is not None:
        stream.write(json.dumps({"event": name, **values}) + "\n")
        stream.flush()


def load_profile(path):
    with open(path, encoding="utf-8") as handle:
        if path.endswith((".yaml", ".yml")):
            sys.exit("the fake only reads JSON profiles")
        profile = json.load(handle)
    fields = profile.get("fields")
    if not isinstance(fields, list) or not fields:
        raise ValueError("profile needs a non-empty fields list")
    for field in fields:
        field["from"] = [field["from"]] if isinstance(field["from"], str) else field["from"]
    return fields


def key(row, columns):
    values = [(row.get(c) or "").strip().lower() for c in columns]
    return "|".join(values) if any(values) else None


def main():
    parser = argparse.ArgumentParser(prog="kinlink link")
    parser.add_argument("command", choices=["link"])
    parser.add_argument("--profile", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--events")
    parser.add_argument("--threshold", type=float, default=0.80)
    parser.add_argument("--auto-match", type=float, default=0.99)
    parser.add_argument("--memory-limit")
    parser.add_argument("--threads")
    parser.add_argument("--temp-dir")
    args = parser.parse_args()

    events = sys.stderr if args.events == "stderr" else None
    started = time.monotonic()
    event(events, "started", contract=1, version="0.0.0-fake")
    try:
        fields = load_profile(args.profile)
        source = (
            sys.stdin
            if args.input == "-"
            else io.StringIO(Path(args.input).read_text(encoding="utf-8"), newline="")
        )
        reader = csv.DictReader(source)
        header = reader.fieldnames or []
        needed = {c for f in fields for c in f["from"]}
        missing = sorted(needed - set(header))
        if not header or missing:
            raise ValueError(f"input is missing columns: {', '.join(missing) or 'all'}")
        rows = {}
        for count, row in enumerate(reader, start=1):
            rows[row[header[0]]] = row
            if count % 10_000 == 0:
                event(events, "reading", records=count)
        event(events, "reading", records=len(rows))
    except (OSError, ValueError, KeyError, csv.Error) as error:
        event(events, "error", code=1, message=str(error))
        return 1

    forced = os.environ.get("KINLINK_FAKE_EXIT")
    if forced:
        event(events, "error", code=int(forced), message="forced failure (KINLINK_FAKE_EXIT)")
        return int(forced)

    event(events, "learning")
    event(events, "learned", weights={f["name"]: 10.0 for f in fields})
    time.sleep(float(os.environ.get("KINLINK_FAKE_SLEEP", "0")))
    event(events, "comparing", part=1, of=1)

    keyed = [f for f in fields if f["type"] in LEVELS]
    seen = set()
    groups = {}
    for record_id, row in rows.items():
        for field in keyed:
            value = key(row, field["from"])
            if value:
                groups.setdefault((field["name"], value), []).append(record_id)

    out = sys.stdout if args.output == "-" else io.StringIO()
    auto = 0
    for ids in groups.values():
        for a, b in combinations(sorted(set(ids)), 2):
            if (a, b) in seen:
                continue
            if "source" in header and rows[a].get("source") == rows[b].get("source") == "existing":
                continue
            seen.add((a, b))
            reasons = {}
            for field in fields:
                if field["type"] not in LEVELS:
                    reasons[field["name"]] = {
                        "level": "not compared by the fake",
                        "similarity": 0.0,
                    }
                    continue
                left, right = key(rows[a], field["from"]), key(rows[b], field["from"])
                if left is None or right is None:
                    reasons[field["name"]] = {
                        "level": "missing",
                        "code": "missing",
                        "similarity": None,
                    }
                elif left == right:
                    label, code = LEVELS[field["type"]]
                    reasons[field["name"]] = {"level": label, "code": code, "similarity": 1.0}
                else:
                    reasons[field["name"]] = {
                        "level": "different",
                        "code": f"{field['type']}.different",
                        "similarity": 0.0,
                    }
            probability = 0.999 if args.auto_match <= 0.999 else args.threshold
            band = "auto" if probability >= args.auto_match else "review"
            auto += band == "auto"
            line = {"a": a, "b": b, "probability": probability, "band": band, "fields": reasons}
            out.write(json.dumps(line) + "\n")
    if args.output == "-":
        out.flush()
    else:
        Path(args.output).write_text(out.getvalue(), encoding="utf-8")
    event(
        events,
        "done",
        records=len(rows),
        pairs=len(seen),
        auto=auto,
        review=len(seen) - auto,
        seconds=round(time.monotonic() - started, 3),
        problems=[],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
