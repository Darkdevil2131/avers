"""Capture mechanics only; fixtures are not scientific data."""
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import ares.api as api_module
import ares.security as security
import scripts.capture_release_runs as capture_module
from scripts.capture_release_runs import Capture, capture_runs, loopback_origin
from scripts.export_release_outputs import export_rows
from scripts.score_release_evaluation import digest
from test_evidence import CONTEXT
from test_release_output_bridge import capture
from test_research import KEYS, client as research_client, project

PROJECT = "10000000-0000-4000-8000-000000000001"
RUN = "10000000-0000-4000-8000-000000000002"
SOURCE_A = "10000000-0000-4000-8000-000000000003"
SOURCE_B = "10000000-0000-4000-8000-000000000004"


def service(tmp_path, *, corrupt=False, status="completed", drift=False, replay_failures=()):
    case, _, replay, report = capture(tmp_path)
    source_data = next(tmp_path.glob("*.archive")).read_bytes()

    def remap(payload):
        replacements = {"run-1": RUN, "a": SOURCE_A, "b": SOURCE_B}
        if isinstance(payload, dict):
            return {replacements.get(k, k): remap(v) for k, v in payload.items()}
        if isinstance(payload, list):
            return [remap(i) for i in payload]
        return replacements.get(payload, payload) if isinstance(payload, str) else payload

    replay, report = remap(replay), remap(report)
    if drift:
        report["outdated_sources"] = [SOURCE_A]
    route = f"/projects/{PROJECT}/runs/{RUN}"
    calls = []
    failures = iter(replay_failures)

    def respond(request):
        assert request.method == "GET" and request.url.path.startswith(route)
        calls.append(request.url.path)
        suffix = request.url.path.removeprefix(route)
        if not suffix:
            return httpx.Response(200, json={"id": RUN, "project_id": PROJECT, "question": case["claim"],
                                             "external": True, "claim_id": "claim-1", "status": status})
        if suffix == "/events":
            assert request.url.params["after"] == "0"
            return httpx.Response(200, json=[{"run_id": RUN, "id": 4, "stage": "report",
                                              "created_at": "2026-12-05T02:01:03+00:00",
                                              "payload": {"status": "completed"}}])
        if suffix == "/replay.json":
            failure = next(failures, None)
            if failure is not None:
                code, retry_after = failure
                headers = {"Retry-After": retry_after} if retry_after is not None else {}
                return httpx.Response(code, headers=headers)
        if suffix in {"/report", "/replay.json"}:
            return httpx.Response(200, json=report if suffix == "/report" else replay)
        assert suffix == f"/sources/{SOURCE_A}/original"
        return httpx.Response(200, content=b"corrupt" if corrupt else source_data)

    return case, calls, httpx.Client(base_url="http://127.0.0.1:8000", transport=httpx.MockTransport(respond))


ASSIGNMENT = {"case": {"project_id": PROJECT, "run_id": RUN}}


def test_capture_seals_authentic_timestamp_and_deduplicates_archives(tmp_path):
    case, calls, client = service(tmp_path)
    with client:
        destination = tmp_path / "capture"
        inputs = {"case": case}
        sealed = capture_runs(client, inputs, ASSIGNMENT, destination,
                              extractor_revision="test-rev", model_pin="2"*64)
    ledger = (destination / "captures.jsonl").read_bytes()
    assert sealed == digest(ledger)
    row = json.loads(ledger)
    assert row["completed_at"] == "2026-12-05T02:01:03+00:00"
    assert sum(p.endswith("/original") for p in calls) == 1
    assert len(list((destination / "snapshots").iterdir())) == 1
    result, = export_rows(inputs, {"case": row}, destination, destination / "archives")
    assert result["stance"] == "contradiction"
    assert result["findings"][0]["quote"].startswith("Café")


@pytest.mark.parametrize("kwargs, message", [
    ({"corrupt": True}, "archive failed checksum"),
    ({"drift": True}, "changed source or review context"),
    ({"status": "queued"}, "not terminal"),
])
def test_capture_errors_do_not_leave_a_bundle(tmp_path, kwargs, message):
    case, _, client = service(tmp_path, **kwargs)
    destination = tmp_path / "capture"
    with client, pytest.raises(ValueError, match=message):
        capture_runs(client, {"case": case}, ASSIGNMENT, destination,
                     extractor_revision="test-rev", model_pin="2"*64)
    assert not destination.exists()


def test_terminal_failure_records_failure_without_fabricating_report(tmp_path):
    case, calls, client = service(tmp_path, status="cancelled")
    destination = tmp_path / "capture"
    with client:
        capture_runs(client, {"case": case}, ASSIGNMENT, destination, extractor_revision="test-rev")
    assert len(calls) == 1
    assert json.loads((destination / "captures.jsonl").read_text())["status"] == "cancelled"


def test_capture_accepts_only_explicit_loopback_endpoints():
    assert loopback_origin("http://127.0.0.1:8000/") == "http://127.0.0.1:8000"
    with pytest.raises(ValueError, match="loopback"):
        loopback_origin("https://example.invalid:8000")


def test_retries_temporary_gateway_responses_then_seals_unmodified_bytes(tmp_path, monkeypatch):
    expected = tmp_path / "expected"
    case, _, client = service(tmp_path)
    with client:
        baseline = capture_runs(client, {"case": case}, ASSIGNMENT, expected,
                                extractor_revision="test-rev", model_pin="2"*64)

    waits = []
    monkeypatch.setattr(capture_module, "time", SimpleNamespace(sleep=waits.append))
    case, calls, client = service(tmp_path, replay_failures=[(429, "60"), (503, "5")])
    destination = tmp_path / "retried"
    with client:
        actual = capture_runs(client, {"case": case}, ASSIGNMENT, destination,
                              extractor_revision="test-rev", model_pin="2"*64)
    assert waits == [60, 5]
    assert sum(path.endswith("/replay.json") for path in calls) == 3
    assert actual == baseline
    assert {p.relative_to(expected): p.read_bytes() for p in expected.rglob("*") if p.is_file()} == {
        p.relative_to(destination): p.read_bytes() for p in destination.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize("failures, message, sleeps, count", [
    ([(401, "1")], "HTTP 401", [], 1),
    ([(403, "1")], "HTTP 403", [], 1),
    ([(404, "1")], "HTTP 404", [], 1),
    ([(302, "1")], "HTTP 302", [], 1),
    ([(500, "1")], "HTTP 500", [], 1),
    ([(429, None)], "Retry-After", [], 1),
    ([(429, "not a delay")], "Retry-After", [], 1),
    ([(429, "121")], "Retry-After", [], 1),
    ([(503, None)], "Retry-After", [], 1),
    ([(429, "0")] * 3, "retry limit reached", [1, 1], 3),
])
def test_stops_on_unsafe_or_exhausted_retries_without_partial_capture(
        tmp_path, monkeypatch, failures, message, sleeps, count):
    waits = []
    monkeypatch.setattr(capture_module, "time", SimpleNamespace(sleep=waits.append))
    case, calls, client = service(tmp_path, replay_failures=failures)
    destination = tmp_path / "capture"
    with client, pytest.raises(ValueError, match=message):
        capture_runs(client, {"case": case}, ASSIGNMENT, destination,
                     extractor_revision="test-rev", model_pin="2"*64)
    assert waits == sleeps
    assert sum(path.endswith("/replay.json") for path in calls) == count
    assert not destination.exists()
    assert not list(tmp_path.glob(".ares-capture-*"))


def test_sleep_budget_shared_by_all_reads_and_response_closed_before_wait(tmp_path, monkeypatch):
    closed = []

    class RetryStream(httpx.SyncByteStream):
        def __iter__(self):
            pytest.fail("The retry response body must not be read")

        def close(self):
            closed.append(True)

    attempts = []

    def respond(request):
        attempts.append(request.url.path)
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer test-only"
        if len(attempts) == 2:
            return httpx.Response(200, content=b"ok")
        return httpx.Response(429, headers={"Retry-After": "60"}, stream=RetryStream())

    waits = []

    def wait(seconds):
        assert closed == [True]
        waits.append(seconds)

    monkeypatch.setattr(capture_module, "time", SimpleNamespace(sleep=wait))
    monkeypatch.setattr(capture_module, "MAX_BATCH_RETRY_SLEEP", 60)
    with httpx.Client(base_url="http://127.0.0.1:8000", headers={"Authorization": "Bearer test-only"},
                      transport=httpx.MockTransport(respond)) as client:
        writer = Capture(client, tmp_path, "test-rev")
        assert writer.get("/first", 2) == b"ok"
        with pytest.raises(ValueError, match="batch retry sleep budget exceeded"):
            writer.get("/second", 2)
    assert waits == [60]
    assert attempts == ["/first", "/first", "/second"]
    assert closed == [True, True]


def test_authenticated_capture_recovers_through_real_api_outage_and_rate_limit(tmp_path, monkeypatch):
    clock = [1000]
    waits = []
    state = tmp_path / "state"
    detached = tmp_path / "detached"

    def wait(seconds):
        waits.append(seconds)
        clock[0] += seconds
        if seconds == 5:
            detached.rename(state)

    # Use the actual FastAPI auth, membership and limit dependencies. Shrink
    # only the test app's identity budget so the setup does not need a burst.
    monkeypatch.setattr(security, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(api_module, "RateLimit", lambda: security.RateLimit(count=3))
    monkeypatch.setattr(capture_module, "time", SimpleNamespace(sleep=wait))
    api = research_client(state)
    pid = project(api)
    root = f"/projects/{pid}"
    statement = "Capture software fixture checks the report path."
    claim = api.post(root + "/claims", json={"statement": statement, "fingerprint": CONTEXT}).raise_for_status().json()
    run = api.post(root + "/runs", json={"question": statement, "claim_id": claim["id"]}).raise_for_status().json()
    rid = run["id"]
    replay_path = root + f"/runs/{rid}/replay.json"
    limited = api.get(replay_path)
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "60"

    cases = {"case": {"case_id": "case", "claim": statement, "run_mode": "provided_corpus",
                     "corpus_sha256": "a" * 64}}
    assignments = {"case": {"project_id": pid, "run_id": rid, "corpus_sha256": "a" * 64}}
    destination = tmp_path / "capture"
    state.rename(detached)
    unavailable = api.get(root + f"/runs/{rid}")
    assert unavailable.status_code == 503 and unavailable.headers["Retry-After"] == "5"
    result = capture_runs(api, cases, assignments, destination, extractor_revision="test-rev")
    assert waits == [5, 60]
    ledger = (destination / "captures.jsonl").read_bytes()
    assert result == digest(ledger) and json.loads(ledger)["status"] == "completed"
    assert (destination / "case.replay.json").read_bytes() == api.get(replay_path).raise_for_status().content
    anonymous = TestClient(api.app)
    outsider = TestClient(api.app, headers={"Authorization": f"Bearer {KEYS['bob']}"})
    assert anonymous.get(replay_path).status_code == 401
    assert outsider.get(replay_path).status_code == 404
