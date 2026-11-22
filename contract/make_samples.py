"""Writes contract/samples/ from a real run of the current linker on a small synthetic set.

Run from the repo root: python contract/make_samples.py
"""

import json
import time
from pathlib import Path

from kinlink.config import parse_project
from kinlink.fields import build_fields
from kinlink.linking import link
from kinlink.synthetic.ghana import generate

SAMPLES = Path(__file__).parent / "samples"
COLUMNS = [
    "record_id",
    "first_name",
    "other_names",
    "surname",
    "date_of_birth",
    "phone",
    "ghana_card",
    "village",
]
PROFILE = {
    "fields": [
        {
            "name": "name",
            "type": "person_name",
            "from": ["first_name", "other_names", "surname"],
            "languages": ["ak", "ha", "en"],
        },
        {
            "name": "birth",
            "type": "birth_date",
            "from": "date_of_birth",
            "formats": ["%d/%m/%Y", "%Y-%m-%d", "%d-%b-%y"],
        },
        {"name": "phone", "type": "phone", "from": "phone", "country_code": "233"},
        {"name": "ghana_card", "type": "identifier", "from": "ghana_card", "match": "exact"},
        {"name": "village", "type": "category", "from": "village"},
    ]
}
THRESHOLD, AUTO_MATCH = 0.80, 0.99


def main() -> None:
    SAMPLES.mkdir(exist_ok=True)
    records = generate(70, seed=11)[COLUMNS]
    records.to_csv(SAMPLES / "records.csv", index=False)
    (SAMPLES / "profile.json").write_text(json.dumps(PROFILE, indent=2) + "\n")

    # `match` is a planned 0.2 option; today's field types would reject it.
    current = {"fields": [{k: v for k, v in f.items() if k != "match"} for f in PROFILE["fields"]]}
    project = parse_project(
        {
            "project": "samples",
            "source": {"type": "csv", "path": "unused.csv", "id": "record_id"},
            "decide": {"auto_match": AUTO_MATCH, "review": THRESHOLD},
            **current,
        },
        SAMPLES,
    )
    fields = build_fields(project.fields)
    started = time.monotonic()
    result = link(fields, records, "record_id", project.thresholds)
    seconds = round(time.monotonic() - started, 3)
    comparisons = {f.name: f.comparison() for f in fields}

    lines, auto, strongest = [], 0, {}
    for row in result.pairs.sort_values(["id_l", "id_r"]).to_dict("records"):
        a, b = sorted((row["id_l"], row["id_r"]))
        reasons = {}
        for name, comparison in comparisons.items():
            level = row[f"{name}__level"]
            if level == "missing":
                reasons[name] = {"level": level, "code": "missing", "similarity": None}
                continue
            index = comparison.labels.index(level)
            similarity = round(index / (len(comparison.labels) - 1), 3)
            reasons[name] = {
                "level": level,
                "code": comparison.codes[index],
                "similarity": similarity,
            }
            if similarity == 1.0:
                strongest[name] = max(
                    strongest.get(name, 0.0), round(float(row[f"{name}__weight"]), 2)
                )
        band = "auto" if row["probability"] >= AUTO_MATCH else "review"
        auto += band == "auto"
        lines.append(
            {
                "a": a,
                "b": b,
                "probability": round(float(row["probability"]), 4),
                "band": band,
                "fields": reasons,
            }
        )
    (SAMPLES / "pairs.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))

    events = [
        {"event": "started", "contract": 1, "version": "0.2.0"},
        {"event": "reading", "records": len(records)},
        {"event": "learning"},
        {"event": "learned", "weights": strongest},
        {"event": "comparing", "part": 1, "of": 1},
        {
            "event": "done",
            "records": len(records),
            "pairs": len(lines),
            "auto": auto,
            "review": len(lines) - auto,
            "seconds": seconds,
            "problems": [],
        },
    ]
    (SAMPLES / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    failure = [
        events[0],
        events[1],
        {
            "event": "error",
            "code": 2,
            "message": "No blocking rule fits within the memory limit of 64MB.",
        },
    ]
    (SAMPLES / "events-error.jsonl").write_text("".join(json.dumps(e) + "\n" for e in failure))
    print(f"{len(records)} records, {len(lines)} pairs ({auto} auto) written to {SAMPLES}")


if __name__ == "__main__":
    main()
