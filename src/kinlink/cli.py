from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

import uvicorn

from kinlink.config import ConfigError, Thresholds
from kinlink.evaluate import evaluate
from kinlink.sources import SourceError
from kinlink.store import QueueView
from kinlink.stream import StreamOptions, run
from kinlink.synthetic.ghana import generate
from kinlink.web.app import create_app
from kinlink.workspace import Workspace


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.handler(args)
    except (ConfigError, SourceError) as error:
        print(f"kinlink: {error}", file=sys.stderr)
        return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kinlink", description="Find duplicate beneficiaries across programmes."
    )
    commands = parser.add_subparsers(required=True)

    command = commands.add_parser("generate", help="write synthetic Ghanaian records")
    command.add_argument("--people", type=int, default=10_000)
    command.add_argument("--seed", type=int, default=7)
    command.add_argument("--out", type=Path, required=True)
    command.set_defaults(handler=_generate)

    command = commands.add_parser(
        "link",
        help="find duplicates: from a project file, or streaming with --profile",
        description="Give a project file, or --profile with --input and --output to stream "
        "records in and pairs out (docs/cli-contract.md).",
    )
    command.add_argument("config", type=Path, nargs="?")
    command.add_argument("--profile", type=Path)
    command.add_argument("--input", help="CSV file, or - for standard input")
    command.add_argument("--output", help="pairs file, or - for standard output")
    command.add_argument("--events", help="stderr, or a file for progress events")
    command.add_argument("--threshold", type=float, help="lowest match probability kept")
    command.add_argument("--auto-match", type=float, help="probability matched without review")
    command.add_argument("--memory-limit", help="e.g. 800MB or 2GB")
    command.add_argument("--threads", type=int)
    command.add_argument("--temp-dir")
    command.set_defaults(handler=_link)

    command = commands.add_parser("evaluate", help="score the last run against known answers")
    command.add_argument("config", type=Path)
    command.add_argument("--truth-column", required=True)
    command.set_defaults(handler=_evaluate)

    command = commands.add_parser("serve", help="open the review page")
    command.add_argument("config", type=Path)
    command.add_argument("--host", default="127.0.0.1")
    command.add_argument("--port", type=int, default=8000)
    command.set_defaults(handler=_serve)
    return parser


def _generate(args: argparse.Namespace) -> int:
    records = generate(args.people, seed=args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    records.to_csv(args.out, index=False)
    print(f"Wrote {len(records):,} records for {args.people:,} people to {args.out}")
    return 0


def _link(args: argparse.Namespace) -> int:
    if args.profile:
        return _stream(args)
    if args.config is None:
        raise ConfigError("give a project file, or --profile with --input and --output")
    workspace = Workspace.open(args.config)
    if args.threshold is not None or args.auto_match is not None:
        current = workspace.project.thresholds
        thresholds = Thresholds(
            auto_match=current.auto_match if args.auto_match is None else args.auto_match,
            review=current.review if args.threshold is None else args.threshold,
        )
        workspace.project = replace(workspace.project, thresholds=thresholds)
    if args.memory_limit is not None:
        workspace.project = replace(workspace.project, memory_limit=args.memory_limit)
    if args.threads is not None:
        workspace.project = replace(workspace.project, threads=args.threads)
    run_id = workspace.run()
    run = workspace.store.runs()[0]
    thresholds = workspace.project.thresholds
    auto = workspace.store.queue(QueueView.AUTO, thresholds, limit=0).total
    review = workspace.store.queue(QueueView.REVIEW, thresholds, limit=0).total
    print(
        f"Run {run_id}: {run.records:,} records, {auto:,} auto-matched pairs, "
        f"{review:,} pairs to review"
    )
    for problem in run.problems:
        print(f"  ! {problem}")
    return 0


def _stream(args: argparse.Namespace) -> int:
    if args.config is not None or not args.input or not args.output:
        raise ConfigError("--profile needs --input and --output, and no project file")
    return run(
        StreamOptions(
            profile=args.profile,
            input=args.input,
            output=args.output,
            events=args.events,
            threshold=0.80 if args.threshold is None else args.threshold,
            auto_match=0.99 if args.auto_match is None else args.auto_match,
            memory_limit=args.memory_limit,
            threads=args.threads,
            temp_dir=args.temp_dir,
        )
    )


def _evaluate(args: argparse.Namespace) -> int:
    workspace = Workspace.open(args.config)
    print(f"{'Method':<52} {'Flagged':>8} {'Precision':>10} {'Recall':>8} {'F1':>6}")
    for score in evaluate(workspace, args.truth_column):
        print(
            f"{score.method:<52} {score.flagged:>8,} {score.precision:>10.1%} "
            f"{score.recall:>8.1%} {score.f1:>6.3f}"
        )
    return 0


def _serve(args: argparse.Namespace) -> int:
    workspace = Workspace.open(args.config)
    print(f"Review page for {workspace.project.name}: http://{args.host}:{args.port}")
    uvicorn.run(create_app(workspace), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
