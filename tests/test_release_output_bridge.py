"""Capture mechanics only; these fixtures are not scientific data."""
import copy
import json

import pytest

from scripts.export_release_outputs import export_case, export_rows
from scripts.score_release_evaluation import digest, score
from test_release_scorer import fixture as scorer_fixture


def capture(tmp_path):
    original = b"software-only source bytes"
    original_hash = digest(original)
    (tmp_path / f"{original_hash}.archive").write_bytes(original)
    text = "Café example not a scientific measurement."
    text_hash = digest(text.encode())
    claim = "Fixture claim."
    a = {"source_id": "a", "label": "S1", "url": "https://example.invalid/1", "digest": text_hash,
         "study_id": "10.4321/software", "quote": text, "start_offset": 0, "end_offset": len(text)}
    b = dict(a, source_id="b", label="S2", url="https://example.invalid/2")
    findings = [{"source_id": c["source_id"], "citation": c["label"], "statement": text,
                 "start_offset": 0, "end_offset": len(text)} for c in (a, b)]
    report = {
        "run_id": "run-1", "question": claim, "citations": [a, b], "findings": findings,
        "collection": {"requested": True, "status": "partial"},
        "assessment": "supported",
        "reviewed_claim": {"assessment": "supported", "claim_id": "claim-1", "statement": claim,
                           "reason": "Reviewer status must not influence product label.", "evidence": []},
        "claim_screen": {"claim_id": "claim-1", "status": "completed", "policy": "deberta-v1", "revision": "test", "model_sha256": "2"*64,
                         "items": [{**findings[0], "signal": "possible_opposition",
                                    "reason": "model_prediction"}]},
    }
    api = {**copy.deepcopy(report), "source_manifest": [
        {"source_id": c["source_id"], "url": c["url"], "text_sha256": text_hash,
         "citations": [c["label"]], "original": {"sha256": original_hash, "access": "open_archive"}}
        for c in (a, b)
    ]}
    replay = {"format": "ares-report-replay-v1", "report": report, "saved_markdown": "",
              "sources": {s: {"text": text, "digest": text_hash} for s in ("a", "b")}}
    case = {"case_id": "case", "claim": claim, "run_mode": "discovery"}
    ledger = {"run_id": "run-1", "completed_at": "2026-12-05T00:00:00Z", "extractor_revision": "pinned-test", "screen_model_sha256": "2"*64}
    return case, ledger, replay, api


def test_uses_explicit_automated_stance_not_human_assessment(tmp_path):
    case, ledger, replay, api = capture(tmp_path)
    result = export_case(case, ledger, replay, api, tmp_path, set())
    assert result["stance"] == "contradiction" and result["collection_status"] == "partial"
    assert result["findings"][0]["quote"].startswith("Café")
    assert result["findings"][0]["extractor_revision"] == "pinned-test"


def test_missing_original_preserves_rank_and_does_not_supply_direction(tmp_path):
    case, ledger, replay, api = capture(tmp_path)
    api["source_manifest"][0]["original"] = None
    result = export_case(case, ledger, replay, api, tmp_path, set())
    assert result["stance"] is None and result["stance_status"] == "failed"
    assert result["findings"][0] is None and result["findings"][1]["quote"]
    assert result["unverified_finding_slots"] == 1


def test_missing_screen_and_missing_case_are_failures_not_abstentions(tmp_path):
    case, ledger, replay, api = capture(tmp_path)
    del replay["report"]["claim_screen"], api["claim_screen"]
    result = export_case(case, ledger, replay, api, tmp_path, set())
    assert result["stance_status"] == "failed" and len(result["findings"]) == 2
    rows = list(export_rows({"case": case}, {}, tmp_path, tmp_path))
    assert rows == [{"case_id": "case", "status": "failed", "failure_reason": "capture_missing"}]


def test_rejects_api_replay_or_original_disagreement(tmp_path):
    case, ledger, replay, api = capture(tmp_path)
    with pytest.raises(ValueError, match="Wrong screening model digest"):
        export_case(case, {**ledger, "screen_model_sha256": "1"*64}, replay, api, tmp_path, set())
    api["claim_screen"]["items"][0]["signal"] = "possible_support"
    with pytest.raises(ValueError, match="API and replay report differ: claim_screen"):
        export_case(case, ledger, replay, api, tmp_path, set())
    api["claim_screen"]["items"][0]["signal"] = "possible_opposition"
    (next(tmp_path.glob("*.archive"))).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="archive hash mismatch"):
        export_case(case, ledger, replay, api, tmp_path, set())


def test_scorer_counts_retrieval_independently_and_does_not_promote_later_slots(tmp_path):
    snapshots, locked_freeze = scorer_fixture(tmp_path)
    output = tmp_path / "outputs.jsonl"
    rows = [json.loads(line) for line in output.read_text().splitlines()]
    first = rows[0]
    first.update(stance=None, stance_status="failed", collection_status="partial",
                 prediction_policy="unanimous-explicit-screen-v1")
    first["findings"] = [None, first["findings"][2]]
    raw = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
    output.write_bytes(raw)
    run_file = tmp_path / "run.json"
    run = json.loads(run_file.read_bytes())
    run["outputs_sha256"] = digest(raw)
    run_file.write_text(json.dumps(run))
    report = score(tmp_path, snapshots, locked_freeze)
    first = report["cases"][0]
    assert not first["first"] and first["any"]
    assert first["prediction"] == "failed" and first["status"] == "stance_failed"
    assert report["domains"]["technology"]["partial_collection"] == 1
