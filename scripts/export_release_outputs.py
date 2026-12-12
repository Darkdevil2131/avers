"""Convert locked ARES API captures into offline release scorer rows; never open gold."""

import argparse
import hashlib
import json
from pathlib import Path
import re

from ares.replay import MAX_BUNDLE_BYTES, replay_markdown
from scripts.score_release_evaluation import HASH, digest, locked_rows, timestamp

POLICY = "unanimous-explicit-screen-v1"
SIGNALS = {"possible_support": "support", "possible_opposition": "contradiction", "unresolved": None}
STATUSES = {"failed", "timeout", "cancelled"}
SAFE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
MATCHED_REPORT_FIELDS = (
    "run_id", "question", "citations", "findings", "claim_screen", "collection",
    "reviewed_claim", "execution", "reasoner", "retrieval", "evidence_next_steps",
)


def verify_capture_pair(report, api_report):
    """Bind diagnostics and scientific inputs to the same immutable API run."""
    for field in MATCHED_REPORT_FIELDS:
        require(report.get(field) == api_report.get(field), f"API and replay report differ: {field}")
    require(not any(api_report.get(field) for field in
                    ("outdated_sources", "review_links_changed", "reclassified_sources")),
            "Saved report has changed source or review context")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def hash_file(path):
    out = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            out.update(chunk)
    return out.hexdigest()


def load_capture(path, expected):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BUNDLE_BYTES + 1)
    require(len(raw) <= MAX_BUNDLE_BYTES, f"Capture over size limit: {path.name}")
    require(digest(raw) == expected, f"Capture hash mismatch: {path.name}")
    return json.loads(raw)


def automated_stance(report, provenance):
    """Aggregate only the product's recorded machine signals; no human fields."""
    screen = report.get("claim_screen")
    collection = (report.get("collection") or {}).get("status")
    if not screen or screen.get("status") not in {"completed", "no_candidates"}:
        return None, "automated_screen_missing_or_failed"
    signals = set()
    actual_predictions = 0
    for item in screen.get("items", []):
        if item.get("reason") != "model_prediction":
            continue
        signal = item["signal"]
        require(signal in SIGNALS, "Unknown automated screening signal")
        label = SIGNALS[signal]
        if item["source_id"] not in provenance:
            if label:
                return None, "unverified_directional_evidence"
            continue
        actual_predictions += 1
        if label:
            signals.add(label)
    if len(signals) == 1:
        return signals.pop(), None
    if len(signals) == 2:
        return "insufficient", "The automated screen recorded both directions."
    if collection in {"partial", "unavailable"} or not actual_predictions:
        return None, "no_verified_automated_prediction"
    return "insufficient", "The automated screen made no directional prediction on verified evidence."


def provenance_for_sources(bundle, report, archives, extractor_revision, archive_hashes):
    require(isinstance(extractor_revision, str) and extractor_revision.strip(),
            "The run must declare a pinned extractor revision")
    descriptors = {}
    for row in report["source_manifest"]:
        sid = row["source_id"]
        require(sid not in descriptors, "Duplicate API source manifest identity")
        descriptors[sid] = row
    verified = {}
    for citation in report["citations"]:
        sid = citation["source_id"]
        row = descriptors.get(sid)
        require(row is not None and row["text_sha256"] == citation["digest"]
                and row["url"] == citation["url"] and citation["label"] in row["citations"],
                "Source identity does not match the API manifest")
        original = row.get("original") or {}
        study = citation.get("study_id")
        if original.get("access") != "open_archive" or not study:
            continue
        checksum = original["sha256"]
        require(isinstance(checksum, str) and HASH.fullmatch(checksum), "Invalid source archive digest")
        path = archives / f"{checksum}.archive"
        if checksum not in archive_hashes:
            if not path.is_file():
                continue
            require(hash_file(path) == checksum, "Original source archive hash mismatch")
            archive_hashes.add(checksum)
        verified[sid] = {
            "canonical_study_id": study, "source_url": citation["url"],
            "source_archive_sha256": checksum, "extracted_text_sha256": bundle["sources"][sid]["digest"],
            "extractor_revision": extractor_revision,
        }
    return verified


def export_case(case, capture, bundle, api_report, archives, archive_hashes):
    replay_markdown(bundle)
    report = bundle["report"]
    require(report["run_id"] == capture["run_id"] and api_report["run_id"] == capture["run_id"],
            "Replay, API report and capture must have the same run ID")
    verify_capture_pair(report, api_report)
    require(report["question"] == case.get("question", case["claim"]), "Wrong case question")
    linked = report.get("reviewed_claim") or {}  # Identity only. Never use assessment or reviewed links for scoring.
    if linked:
        require(linked.get("statement") == case["claim"], "Wrong linked claim")
    screen = report.get("claim_screen") or {}
    if screen:
        model = screen.get("model_sha256")
        require(isinstance(model, str) and HASH.fullmatch(model)
                and capture.get("screen_model_sha256") == model, "Wrong screening model digest")
    if case["run_mode"] == "provided_corpus":
        corpus = case.get("corpus_sha256")
        require(isinstance(corpus, str) and HASH.fullmatch(corpus)
                and capture.get("corpus_sha256") == corpus, "Wrong provided corpus digest")
    collection = report.get("collection") or {}
    status = collection.get("status")
    require(collection.get("requested") is (case["run_mode"] == "discovery"), "Wrong case collection mode")
    timestamp(capture["completed_at"])
    provenance = provenance_for_sources(bundle, api_report, archives, capture["extractor_revision"], archive_hashes)
    findings = []
    for finding in report["findings"]:
        source = provenance.get(finding["source_id"])
        findings.append({
            **source, "quote": finding["statement"],
            "start_offset": finding["start_offset"], "end_offset": finding["end_offset"],
        } if source else None)  # Never improve ranking by deleting an unverified earlier slot.
    stance, reason = automated_stance(report, provenance)
    return {
        "case_id": case["case_id"], "status": "completed", "completed_at": capture["completed_at"],
        "prediction_policy": POLICY, "stance": stance,
        "stance_status": "failed" if stance is None else "predicted",
        "evidence_gap": reason, "collection_status": status,
        "unverified_finding_slots": sum(f is None for f in findings),
        "findings": findings,
    }


def export_rows(inputs, captures, capture_dir, archives):
    require(bool(inputs) and captures.keys() <= inputs.keys(), "Captures must correspond to frozen input cases")
    archive_hashes = set()
    for case_id, case in inputs.items():
        require(SAFE_ID.fullmatch(case_id), "Unsafe case identifier")
        capture = captures.get(case_id)
        if capture is None:
            yield {"case_id": case_id, "status": "failed", "failure_reason": "capture_missing"}
        elif capture["status"] in STATUSES:
            yield {"case_id": case_id, "status": capture["status"]}
        else:
            require(capture["status"] == "completed", "Unknown capture status")
            bundle = load_capture(capture_dir / f"{case_id}.replay.json", capture["replay_sha256"])
            report = load_capture(capture_dir / f"{case_id}.report.json", capture["report_sha256"])
            yield export_case(case, capture, bundle, report, archives, archive_hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--inputs-sha256", required=True)
    parser.add_argument("--captures", type=Path, required=True)
    parser.add_argument("--captures-sha256", required=True)
    parser.add_argument("--capture-dir", type=Path, required=True)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    inputs = locked_rows(args.inputs, args.inputs_sha256)
    captures = locked_rows(args.captures, args.captures_sha256)
    rows = list(export_rows(inputs, captures, args.capture_dir, args.archives))
    # No partial output file if any supplied capture fails verification.
    raw = b"".join(json.dumps(row, sort_keys=True).encode() + b"\n" for row in rows)
    with args.output.open("xb") as handle:
        handle.write(raw)
    print(digest(raw))  # Save on the independent run ledger before opening gold.


if __name__ == "__main__":
    main()
