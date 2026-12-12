"""Structural safeguards only; these fixtures confer no scientific validation."""
import json

import pytest

from scripts.check_release_freeze import DOMAINS, STANCES, digest, examine, lineage_count


def cohort(root, *, leak=None, aliases=False, min_clusters=1, discovery_target=False):
    archives = root / "archives"
    raw = b"test-only archive"
    archive_hash = digest(raw)
    archives.mkdir()
    (archives / f"{archive_hash}.archive").write_bytes(raw)
    snapshots = root / "snapshots"
    extracted = "An exact Café result."
    text_hash = digest(extracted.encode())
    snapshots.mkdir()
    (snapshots / f"{text_hash}.txt").write_text(extracted, encoding="utf-8")
    span = {
        "canonical_study_id": "10.4321/release",
        "source_url": "https://example.invalid/release",
        "source_archive_sha256": archive_hash,
        "extracted_text_sha256": text_hash,
        "extractor_revision": "software-only",
        "start_offset": 0, "end_offset": len(extracted), "quote": extracted,
        "observation_cluster_id": "release-span-cluster", "reuse_status": "open_reuse",
        "passage_locator": "test passage",
    }
    inputs, gold = [], []
    for domain in DOMAINS:
        for stance in STANCES:
            case_id = f"{domain}-{stance}"
            inputs.append({"case_id": case_id, "claim": "Test only", "domain": domain, "run_mode": "discovery"})
            gold.append({
                "case_id": case_id, "stance": stance, "spans": [] if stance == "insufficient" else [span],
                "observation_cluster_id": "release-" + case_id, "reviewer_ids": ["r1", "r2"],
                "independent_stances": {"r1": stance, "r2": stance},
                "adjudicator_id": "r3", "adjudication_id": "adjudication-" + case_id,
                "evidence_gap": "software fixture" if stance == "insufficient" else None,
            })
    if discovery_target:
        inputs[0]["claim"] += " 10.4321/release"
    if aliases:
        gold[0]["adjudicator_id"] = "R1"
    dev = {"case_id": "dev", "canonical_study_id": "10.4321/development",
           "observation_cluster_id": "development-cluster",
           "extracted_text_sha256": "a"*64, "source_archive_sha256": "b"*64}
    if leak == "study":
        dev["canonical_study_id"] = "https://doi.org/10.4321/RELEASE"
    elif leak == "publication_locator":
        # Different DOI/PMCID spellings, archive hash, text hash, and cluster.
        dev["source_url"] = "https://europepmc.org/articles/PMC1234567"
        span["canonical_study_id"] = "PMC1234567"
        span["source_url"] = "https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/"
    elif leak == "cluster":
        dev["observation_cluster_id"] = gold[-1]["observation_cluster_id"]
    elif leak == "archive":
        dev["source_archive_sha256"] = archive_hash
    elif leak == "text":
        dev["extracted_text_sha256"] = text_hash

    def write(name, value, is_manifest=False):
        if is_manifest:
            raw = b"".join(json.dumps(r).encode() + b"\n" for r in sorted(value, key=lambda r: r["case_id"]))
        else:
            raw = json.dumps(value).encode()
        (root / name).write_bytes(raw)
        return digest(raw)

    freeze = write("freeze.json", {
        "frozen_at": "2026-12-05T00:00:00Z", "top_k": 5,
        "minimum_cases_per_domain_and_stance": min_clusters,
        "inputs_sha256": write("inputs.jsonl", inputs, True),
        "gold_sha256": write("gold.jsonl", gold, True),
        "development_sha256": write("development.jsonl", [dev], True),
        "reviewers_sha256": write("reviewers.json", {
            f"r{i}": {"domains": list(DOMAINS), "qualification": "software fixture only"} for i in range(1, 4)
        }),
    })
    return snapshots, archives, freeze


def test_valid_structure_does_not_verify_expertise_scientific_accuracy_or_signoff(tmp_path):
    report = examine(tmp_path, *cohort(tmp_path))
    assert report["structural_preflight_passed"]
    assert report["verified_archive_byte_counts"] == 1
    assert report["domain_stance_counts"]["medicine"]["contradiction"] == 1
    assert not report["independent_signoff_verified"] and not report["scientific_accuracy_verified"]


@pytest.mark.parametrize("overlap,identity", [
    ("study", "study"), ("publication_locator", "study"),
    ("cluster", "observation"), ("archive", "archive"), ("text", "text"),
])
def test_blocks_development_overlap(tmp_path, overlap, identity):
    report = examine(tmp_path, *cohort(tmp_path, leak=overlap))
    assert not report["structural_preflight_passed"]
    assert any(entry.get("matched_on") == [identity] for entry in report["failures"])


def test_rejects_self_adjudication_too_few_clusters_and_gold_in_discovery_input(tmp_path):
    report = examine(tmp_path, *cohort(tmp_path, aliases=True, min_clusters=2, discovery_target=True))
    assert not report["structural_preflight_passed"]
    assert {"missing_distinct_qualified_reviewer_declarations", "below_frozen_cluster_minimum",
            "discovery_contains_gold_identifier"} <= {item["reason"] for item in report["failures"]}


def test_hash_lock_and_archive_integrity(tmp_path):
    snapshots, archives, freeze = cohort(tmp_path)
    archive, = archives.glob("*.archive")
    archive.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="archive snapshot hash"):
        examine(tmp_path, snapshots, archives, freeze)
    (tmp_path / "reviewers.json").write_text("{}")
    with pytest.raises(ValueError, match="Manifest hash mismatch: reviewers.json"):
        examine(tmp_path, snapshots, archives, freeze)


def test_renamed_or_indirectly_connected_copies_are_one_lineage():
    assert lineage_count([
        {("study", "a"), ("archive", "one"), ("observation", "x")},
        {("study", "b"), ("archive", "one"), ("observation", "y")},
        {("study", "b"), ("archive", "two"), ("observation", "z")},
        {("study", "c"), ("archive", "three"), ("observation", "w")},
    ]) == 2


@pytest.mark.parametrize("payload,reason", [
    ({"extra": {"answer": "withheld"}}, "unexpected_worker_input"),
    ({"fingerprint": {"measurement": "doi:10.4321%2Frelease"}}, "discovery_contains_gold_identifier"),
    ({"fingerprint": {"subject": "PMC12345678"}}, "discovery_contains_gold_identifier"),
    ({"fingerprint": {"stance": "support"}}, "unexpected_worker_input"),
    ({"allowed_context": "See https://example.invalid/release"}, "discovery_contains_gold_identifier"),
    ({"question": "Look for an exact  CAFÉ result."}, "discovery_contains_gold_quote"),
])
def test_discovery_worker_envelope(tmp_path, payload, reason):
    snapshots, archives, _ = cohort(tmp_path)
    path = tmp_path / "inputs.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    next(row for row in rows if row["case_id"] == "space-support").update(payload)
    path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
    meta = tmp_path / "freeze.json"
    meta.write_text(json.dumps({**json.loads(meta.read_bytes()), "inputs_sha256": digest(path.read_bytes())}))
    result = examine(tmp_path, snapshots, archives, digest(meta.read_bytes()))
    assert not result["structural_preflight_passed"]
    assert {"case_id": "space-support", "reason": reason} in result["failures"]


def test_identifier_guard_works_without_reference_spans_and_allows_corpus_digest():
    from scripts.check_release_freeze import worker_input_errors

    case = {"claim": "Fixture", "run_mode": "discovery", "fingerprint": {"subject": "PMID: 12345"}}
    assert list(worker_input_errors(case, [])) == ["discovery_contains_gold_identifier"]
    case.update(run_mode="provided_corpus", corpus_sha256="a" * 64, fingerprint={"subject": "Fixture"})
    assert not list(worker_input_errors(case, []))
