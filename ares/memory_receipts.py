"""Deterministic evidence-dependency receipt for pending and reviewed memory."""
from hashlib import sha256
import json


def snapshot_dependencies(citations, reviewed_claim):
    """Commit to evidence/review versions, without assigning a scientific belief."""
    reviewed = reviewed_claim or {}
    evidence = [*citations, *[row for row in reviewed.get("evidence", [])
                             if not row.get("exclusions")]]
    dependencies = [
        {"source_id": source_id, "snapshot_sha256": digest, "review_version": version}
        for source_id, digest, version in sorted({
            (row["source_id"], row["digest"], row["review_version"]) for row in evidence
        })
    ]
    snapshot = {
        "format": "ares-memory-evidence-v1",
        "dependencies": dependencies,
        "claim_id": reviewed.get("claim_id"),
        "claim_review_link_count": reviewed.get("link_count"),
        "study_grouping_policy": (reviewed.get("study_dependency_audit") or {}).get("schema_version"),
    }
    return {**snapshot, "sha256": sha256(json.dumps(
        snapshot, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()).hexdigest()}
