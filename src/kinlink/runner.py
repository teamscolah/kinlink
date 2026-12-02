"""`kinlink-runner`: run `kinlink link` over HTTP, one run at a time, keeping nothing.

POST /run takes JSON lines: an options line, then one record per line. It streams back JSON lines,
each a pair or a progress event from docs/cli-contract.md, tagged with "type". Meant for a trusted
network next to the program that calls it; it has no login.

This module imports only the web server, so an idle runner stays small; each run is a separate
`kinlink link` process that loads the matching libraries and exits.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import shutil
import signal
import sys
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import anyio
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

ID = "id"
RECORDS = "records.csv"
SOURCE = "source"
STOP_GRACE_SECONDS = 10


class _ClosingStreamingResponse(StreamingResponse):
    # A client that disconnects mid-stream leaves the run's generator suspended, so its cleanup,
    # which frees the runner, would only happen at garbage collection.
    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.body_iterator.aclose()


def create_runner_app() -> FastAPI:
    app = FastAPI(title="kinlink-runner", docs_url=None, redoc_url=None)
    app.state.running = False

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/run")
    async def run(request: Request) -> Any:
        if app.state.running:
            return JSONResponse({"message": "a run is already in progress"}, status_code=429)
        lines = _lines(request.stream())
        try:
            options = _options(await anext(lines, ""))
        except ValueError as error:
            return JSONResponse({"message": str(error)}, status_code=400)
        app.state.running = True
        work = Path(tempfile.mkdtemp(prefix="kinlink-runner-"))
        try:
            # The whole body is saved before responding: a streaming response also reads the
            # request channel to notice disconnects, and would swallow unread body chunks.
            await _save_records(lines, _columns(options["profile"]), work / RECORDS)
        except BaseException as error:
            shutil.rmtree(work, ignore_errors=True)
            app.state.running = False
            if isinstance(error, (ValueError, OSError)):
                return JSONResponse({"message": f"bad record line: {error}"}, status_code=400)
            raise
        return _ClosingStreamingResponse(
            _run(app, options, work), media_type="application/x-ndjson; charset=utf-8"
        )

    return app


def _options(line: str) -> dict[str, Any]:
    try:
        options = json.loads(line)
    except json.JSONDecodeError as error:
        raise ValueError("the first line must be the options as JSON") from error
    if not isinstance(options, dict) or not isinstance(options.get("profile"), dict):
        raise ValueError("the options line needs a 'profile' object with 'fields'")
    return options


def _columns(profile: dict[str, Any]) -> list[str]:
    # Read without building the fields, which would load Splink into the idle runner.
    columns: list[str] = []
    for field in profile.get("fields") or []:
        if not isinstance(field, dict):
            continue
        sources = field.get("from")
        named = [sources] if isinstance(sources, str) else list(sources or [])
        named += [v for k, v in field.items() if k.endswith("_column") and isinstance(v, str)]
        for column in named:
            if column not in columns and column not in (ID, SOURCE):
                columns.append(column)
    return [ID, *columns, SOURCE]


def _command(options: dict[str, Any], work: Path) -> list[str]:
    command = [sys.executable, "-m", "kinlink.cli", "link", "--profile", str(work / "profile.json")]
    command += ["--input", str(work / RECORDS), "--output", "-", "--events", "stderr"]
    command += ["--temp-dir", str(work)]
    flags = {
        "threshold": "--threshold",
        "auto_match": "--auto-match",
        "memory_limit": "--memory-limit",
        "threads": "--threads",
    }
    for key, flag in flags.items():
        if options.get(key) is not None:
            command += [flag, str(options[key])]
    return command


async def _run(app: FastAPI, options: dict[str, Any], work: Path):
    process = None
    try:
        (work / "profile.json").write_text(json.dumps(options["profile"]))
        process = await asyncio.create_subprocess_exec(
            *_command(options, work),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        tasks = [
            asyncio.create_task(_relay(process.stdout, "pair", queue)),
            asyncio.create_task(_relay(process.stderr, "event", queue)),
        ]
        finished, ended_with_event = 0, False
        while finished < 2:
            line = await queue.get()
            if line is None:
                finished += 1
                continue
            ended_with_event = '"event": "done"' in line or '"event": "error"' in line
            yield line
        code = await process.wait()
        await asyncio.gather(*tasks, return_exceptions=True)
        if code != 0 and not ended_with_event:
            yield json.dumps({"type": "event", "event": "error", **_exit_error(code)}) + "\n"
    finally:
        # A disconnect arrives as a cancellation, which would cancel these awaits too and leave
        # the runner answering 429 for good.
        with anyio.CancelScope(shield=True):
            if process is not None and process.returncode is None:
                await _stop(process)
        shutil.rmtree(work, ignore_errors=True)
        app.state.running = False


async def _save_records(lines: AsyncIterator[str], columns: list[str], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        async for line in lines:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError("each record must be a JSON object")
            writer.writerow(["" if record.get(c) is None else record.get(c) for c in columns])


def _exit_error(code: int) -> dict[str, Any]:
    # SIGKILL with no error event of its own is the kernel's out-of-memory killer in practice.
    if code == -signal.SIGKILL:
        return {"code": 2, "message": "the run ran out of memory and was stopped"}
    return {"code": 3, "message": f"kinlink exited with code {code}"}


async def _relay(stream: asyncio.StreamReader, kind: str, queue: asyncio.Queue) -> None:
    async for raw in stream:
        text = raw.decode().strip()
        if not text.startswith("{"):
            continue
        payload = json.loads(text)
        if kind == "event" and "event" not in payload:
            continue
        await queue.put(json.dumps({"type": kind, **payload}) + "\n")
    await queue.put(None)


async def _stop(process) -> None:
    process.terminate()
    try:
        await asyncio.wait_for(process.wait(), STOP_GRACE_SECONDS)
    except TimeoutError:
        process.kill()
        await process.wait()


async def _lines(chunks: AsyncIterator[bytes]) -> AsyncIterator[str]:
    pending = b""
    async for chunk in chunks:
        pending += chunk
        *complete, pending = pending.split(b"\n")
        for line in complete:
            if line.strip():
                yield line.decode()
    if pending.strip():
        yield pending.decode()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kinlink-runner", description="Run kinlink link over HTTP on a trusted network."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    uvicorn.run(create_runner_app(), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
