"""Scorer mechanics only. These fixtures are not scientific validation."""
import json

import pytest

from scripts.score_release_evaluation import digest, score


def fixture(tmp_path, *, late=False, mismatch=False):
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    text = "Other. Café found the full example sentence. Café found the full example sentence."
    source_hash = digest(text.encode())
    (snapshots / f"{source_hash}.txt").write_bytes(text.encode())
    start, end = 7, 44
    same_elsewhere = text.index("Café", end)
    span = {"canonical_study_id": "fixture-study", "source_url": "https://example.invalid/test",
            "source_archive_sha256": "a"*64, "extracted_text_sha256": source_hash,
            "extractor_revision": "test", "start_offset": start, "end_offset": end}
    partial = {**span, "end_offset": end-1}
    duplicate = {**span, "start_offset": same_elsewhere, "end_offset": same_elsewhere + end-start}
    quoted = lambda row: {**row, "quote": text[row["start_offset"]:row["end_offset"]]}
    completed = "2026-12-01T03:00:00Z" if late else "2026-12-01T01:30:00Z"

    def manifest(name, values):
        raw = b"".join(json.dumps(row).encode() + b"\n" for row in values)
        (tmp_path / name).write_bytes(raw)
        return digest(raw)

    frozen = {
        "frozen_at": "2026-12-01T00:00:00Z", "top_k": 2,
        "inputs_sha256": manifest("inputs.jsonl", [
            {"case_id": str(i), "domain": "technology", "run_mode": "provided_corpus"} for i in range(4)
        ]),
        "gold_sha256": manifest("gold.jsonl", [
            {"case_id": "0", "stance": "support", "spans": [span]},
            {"case_id": "1", "stance": "contradiction", "spans": [span]},
            {"case_id": "2", "stance": "insufficient", "spans": []},
            {"case_id": "3", "stance": "insufficient", "spans": []},
        ]),
    }
    freeze = json.dumps(frozen).encode()
    (tmp_path / "freeze.json").write_bytes(freeze)
    output_hash = manifest("outputs.jsonl", [
        {"case_id": "0", "status": "completed", "stance": "support", "completed_at": completed,
         "findings": [quoted(partial), quoted(duplicate), quoted(span)]},
        {"case_id": "1", "status": "completed", "stance": "insufficient",
         "completed_at": "2026-12-01T01:30:00Z",
         "findings": [{**span, "quote": "incorrect"} if mismatch else {**span, "quote": text[start:end]}]},
        {"case_id": "2", "status": "completed", "stance": "insufficient",
         "completed_at": "2026-12-01T01:45:00Z", "findings": [], "evidence_gap": "No data."},
    ])
    (tmp_path / "run.json").write_text(json.dumps({
        "run_id": "mechanics-only", "freeze_sha256": digest(freeze), "outputs_sha256": output_hash,
        "started_at": "2026-12-01T01:00:00Z", "cutoff_at": "2026-12-01T02:00:00Z",
    }))
    return snapshots, digest(freeze)


def test_offsets_top_k_and_failures_are_scored_separately(tmp_path):
    snapshots, freeze = fixture(tmp_path)
    result = score(tmp_path, snapshots, freeze)
    technology = result["domains"]["technology"]
    first, second, abstention, missing = result["cases"]
    assert not first["first"] and not first["any"]  # Partial, same text at wrong offset, exact beyond k.
    assert second["first"] and second["any"]
    assert abstention["prediction"] == "insufficient"
    assert missing["status"] == "missing" and missing["prediction"] == "failed"
    assert technology["first"]["hits"] == 1 and technology["first"]["total"] == 2
    assert technology["abstentions"] == 2 and technology["failures"] == 1
    assert technology["contradiction_macro_f1"] == .5
    assert not result["numeric_thresholds_met_in_every_domain"]
    assert not result["independent_signoff_verified"]


def test_late_result_counts_as_failure(tmp_path):
    snapshots, freeze = fixture(tmp_path, late=True)
    result = score(tmp_path, snapshots, freeze)
    assert result["cases"][0]["status"] == "late"
    assert result["domains"]["technology"]["confusion"]["support"]["failed"] == 1


def test_freeze_and_locked_worker_output_cannot_be_silently_replaced(tmp_path):
    snapshots, freeze = fixture(tmp_path)
    with pytest.raises(ValueError, match="curator-provided digest"):
        score(tmp_path, snapshots, "0"*64)
    (tmp_path / "outputs.jsonl").write_text("")
    with pytest.raises(ValueError, match="Manifest hash mismatch"):
        score(tmp_path, snapshots, freeze)


def test_rejects_wrong_quote_even_with_correct_source_identity(tmp_path):
    snapshots, freeze = fixture(tmp_path, mismatch=True)
    with pytest.raises(ValueError, match="quotation does not match"):
        score(tmp_path, snapshots, freeze)
