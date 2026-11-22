"""Benchmark Kinlink on synthetic Ghanaian records of several sizes.

    python benchmarks/run.py                       # 1,000, 10,000 and 100,000 people
    python benchmarks/run.py --people 1000 10000   # chosen sizes
    python benchmarks/run.py --memory-limit 600MB  # compare in parts that fit 600 MB

Each size runs in its own process so peak memory is measured per size. Results are printed as a
Markdown table and written to benchmarks/results.md.
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import yaml

HERE = Path(__file__).parent
PROJECT = HERE.parent / "examples" / "ghana" / "kinlink.yaml"


def run_one(people: int, seed: int, memory_limit: str | None) -> dict:
    from kinlink.evaluate import evaluate
    from kinlink.synthetic.ghana import generate
    from kinlink.workspace import Workspace

    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        records = generate(people, seed=seed)
        records.to_csv(work / "records.csv", index=False)
        project = yaml.safe_load(PROJECT.read_text())
        project["source"]["path"] = "records.csv"
        project["data_dir"] = ".kinlink"
        if memory_limit:
            project["memory_limit"] = memory_limit
        (work / "kinlink.yaml").write_text(yaml.safe_dump(project))

        workspace = Workspace.open(work / "kinlink.yaml")
        started = time.monotonic()
        workspace.run()
        seconds = time.monotonic() - started
        peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        scores = {score.method: score for score in evaluate(workspace, "true_person_id")}

    auto = next(s for m, s in scores.items() if m.startswith("Kinlink, auto-match ("))
    review = next(s for m, s in scores.items() if m.startswith("Kinlink, auto-match + review"))
    exact = next(s for m, s in scores.items() if m.startswith("Exact match"))
    # ru_maxrss is in bytes on macOS and kilobytes on Linux.
    peak_mb = peak_kb / 1e6 if sys.platform == "darwin" else peak_kb / 1e3
    return {
        "people": people,
        "records": len(records),
        "true_pairs": auto.true_pairs,
        "seconds": round(seconds, 1),
        "peak_mb": round(peak_mb),
        "auto_precision": auto.precision,
        "auto_recall": auto.recall,
        "review_precision": review.precision,
        "review_recall": review.recall,
        "exact_recall": exact.recall,
    }


def table(rows: list[dict]) -> str:
    lines = [
        "| Records | True pairs | Time | Peak memory | Auto-match precision | Auto-match recall "
        "| With review: precision | With review: recall | Exact match recall |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(
            f"| {r['records']:,} | {r['true_pairs']:,} | {r['seconds']} s | {r['peak_mb']:,} MB "
            f"| {r['auto_precision']:.1%} | {r['auto_recall']:.1%} | {r['review_precision']:.1%} "
            f"| {r['review_recall']:.1%} | {r['exact_recall']:.1%} |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--people", type=int, nargs="+", default=[1_000, 10_000, 100_000])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--memory-limit", help="e.g. 600MB: compare in parts that fit")
    parser.add_argument("--one", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.one:
        print(json.dumps(run_one(args.one, args.seed, args.memory_limit)))
        return 0

    rows = []
    for people in args.people:
        print(f"{people:,} people…", file=sys.stderr)
        command = [sys.executable, __file__, "--one", str(people), "--seed", str(args.seed)]
        if args.memory_limit:
            command += ["--memory-limit", args.memory_limit]
        output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        rows.append(json.loads(output.strip().splitlines()[-1]))

    machine = f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
    report = (
        f"# Benchmark results\n\nRun {date.today().isoformat()} on {machine}, "
        f"`--seed {args.seed}`, the example Ghana project, "
        f"{f'memory limit {args.memory_limit}' if args.memory_limit else 'no memory limit'}."
        f"\n\n{table(rows)}\n\nPeak memory is the whole benchmark process, which also "
        "generates the records and scores the result.\n"
    )
    (HERE / "results.md").write_text(report)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
