import asyncio
import json
import sys
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

from kinlink import runner
from kinlink.runner import _columns, _exit_error, create_runner_app

SAMPLES = Path(__file__).parent.parent / "contract" / "samples"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_runner_app())


def body(options: dict, records: list[dict]) -> str:
    return "\n".join(json.dumps(line) for line in [options, *records]) + "\n"


def sample_records() -> list[dict]:
    frame = pd.read_csv(SAMPLES / "records.csv", dtype=str, keep_default_na=False)
    frame = frame.rename(columns={"record_id": "id"})
    return frame.to_dict("records")


def lines(response) -> list[dict]:
    return [json.loads(line) for line in response.iter_lines() if line]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_run_streams_pairs_and_events(client):
    profile = json.loads((SAMPLES / "profile.json").read_text())
    options = {"profile": profile, "threshold": 0.8, "auto_match": 0.99, "memory_limit": "1GB"}
    with client.stream("POST", "/run", content=body(options, sample_records())) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        received = lines(response)
    events = [line for line in received if line["type"] == "event"]
    pairs = [line for line in received if line["type"] == "pair"]
    assert events[0]["event"] == "started"
    assert events[-1]["event"] == "done"
    assert events[-1]["pairs"] == len(pairs) > 0
    assert {"a", "b", "probability", "band", "fields"} <= set(pairs[0])


def test_existing_records_are_only_paired_with_new_ones(client):
    profile = json.loads((SAMPLES / "profile.json").read_text())
    records = sample_records()
    for i, record in enumerate(records):
        record["source"] = "new" if i % 3 == 0 else "existing"
    source = {r["id"]: r["source"] for r in records}
    with client.stream("POST", "/run", content=body({"profile": profile}, records)) as response:
        pairs = [line for line in lines(response) if line["type"] == "pair"]
    assert pairs
    assert all("new" in (source[p["a"]], source[p["b"]]) for p in pairs)


def test_a_failed_run_ends_with_an_error_event(client):
    profile = {"fields": [{"name": "name", "type": "person_name", "from": ["first", "last"]}]}
    with client.stream("POST", "/run", content=body({"profile": profile}, [{"id": "A"}])) as r:
        received = lines(r)
    assert received[-1]["type"] == "event"
    assert received[-1]["event"] == "error"
    assert received[-1]["code"] in (1, 3)


def test_bad_options_line_is_refused(client):
    response = client.post("/run", content='{"no_profile": true}\n')
    assert response.status_code == 400
    assert "profile" in response.json()["message"]


def test_second_run_while_busy_gets_429(client):
    client.app.state.running = True
    response = client.post("/run", content=body({"profile": {"fields": []}}, []))
    assert response.status_code == 429


def test_a_killed_run_is_reported_as_out_of_memory():
    assert _exit_error(-9)["code"] == 2
    assert _exit_error(3)["code"] == 3


def test_a_disconnect_during_upload_frees_the_runner(client, monkeypatch):
    async def disconnect(*_args):
        raise ClientDisconnect

    monkeypatch.setattr(runner, "_save_records", disconnect)
    profile = json.loads((SAMPLES / "profile.json").read_text())
    with pytest.raises(ClientDisconnect):
        client.post("/run", content=body({"profile": profile}, sample_records()))
    assert client.app.state.running is False


def test_a_disconnect_while_streaming_frees_the_runner(monkeypatch):
    async def endless(app, _options, _work):
        try:
            while True:
                yield '{"type": "event", "event": "started"}\n'
                await asyncio.sleep(0)
        finally:
            app.state.running = False

    monkeypatch.setattr(runner, "_run", endless)
    app = create_runner_app()
    profile = json.loads((SAMPLES / "profile.json").read_text())
    request = [{"type": "http.request", "body": body({"profile": profile}, []).encode()}]

    async def receive():
        return request.pop() if request else {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            raise OSError("client went away")

    scope = {
        "type": "http",
        "asgi": {"spec_version": "2.4"},
        "method": "POST",
        "path": "/run",
        "headers": [],
        "query_string": b"",
    }

    async def disconnect_then_look():
        with pytest.raises(ClientDisconnect):
            await asyncio.wait_for(app(scope, receive, send), timeout=5)
        return app.state.running

    assert asyncio.run(disconnect_then_look()) is False


def test_a_disconnect_noticed_by_the_server_stops_the_run_and_frees_the_runner(monkeypatch):
    started = '{"event": "started"}'
    script = f"import sys, time; print({started!r}, file=sys.stderr, flush=True); time.sleep(30)"
    monkeypatch.setattr(runner, "_command", lambda _options, _work: [sys.executable, "-c", script])
    app = create_runner_app()
    profile = json.loads((SAMPLES / "profile.json").read_text())
    request = [{"type": "http.request", "body": body({"profile": profile}, []).encode()}]
    streamed = asyncio.Event()

    async def receive():
        if request:
            return request.pop()
        await streamed.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            streamed.set()

    # uvicorn's spec version: Starlette notices the disconnect itself and cancels the stream.
    scope = {
        "type": "http",
        "asgi": {"spec_version": "2.3"},
        "method": "POST",
        "path": "/run",
        "headers": [],
        "query_string": b"",
    }

    async def disconnect_then_look():
        await asyncio.wait_for(app(scope, receive, send), timeout=20)
        return app.state.running

    assert asyncio.run(disconnect_then_look()) is False


def test_every_column_a_field_reads_is_kept_not_only_from():
    profile = {
        "fields": [
            {"name": "birth", "type": "birth_date", "from": "dob", "age_column": "age"},
            {"name": "name", "type": "person_name", "from": ["first", "last"]},
        ]
    }
    assert _columns(profile) == ["id", "dob", "age", "first", "last", "source"]
