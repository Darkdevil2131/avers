"""Capture mechanics only; fixtures are not scientific data."""
import json

import httpx
import pytest

from scripts.capture_release_runs import capture_runs, loopback_origin
from scripts.export_release_outputs import export_rows
from scripts.score_release_evaluation import digest
from test_release_output_bridge import capture

PROJECT = "10000000-0000-4000-8000-000000000001"
RUN = "10000000-0000-4000-8000-000000000002"
SOURCE_A = "10000000-0000-4000-8000-000000000003"
SOURCE_B = "10000000-0000-4000-8000-000000000004"


def service(tmp_path, *, corrupt=False, status="completed", drift=False):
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
