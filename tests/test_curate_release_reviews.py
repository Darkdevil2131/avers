"""Curator tool mechanics only. No real reviewers or scientific evidence."""
import copy

import pytest

from scripts.curate_release_reviews import adjudication_packets, finalize, prepare, verify_catalogs
from scripts.score_release_evaluation import digest


def case_fixture(tmp_path):
    text = "Café fixture, not evidence."
    archive = b"test-only archive"
    text_sha = digest(text.encode())
    archive_sha = digest(archive)
    (tmp_path / f"{text_sha}.txt").write_text(text)
    (tmp_path / f"{archive_sha}.archive").write_bytes(archive)
    inputs = {"case": {"domain": "technology", "run_mode": "discovery", "claim": "Mechanics only",
                       "allowed_context": "Review the measured endpoint.", "worker_unsafe_debug": "never share"}}
    sources = {"case": {"observation_cluster_id": "fixture-cluster", "references": [{
        "source_ref": "r1", "canonical_study_id": "fixture-source", "observation_cluster_id": "fixture-cluster",
        "source_url": "https://example.invalid/f", "source_archive_sha256": archive_sha, "extracted_text_sha256": text_sha,
        "extractor_revision": "fixture", "reuse_status": "open_reuse", "suggested_stance": "never share",
    }]}}
    roster = {"technology": {role: {"person_id": f"p{i}", "qualification": "software fixture only",
                                     "credential_check_id": f"fixture-{i}", "independent_of_development": True}
                             for i, role in enumerate(("first", "second", "adjudicator"))}}
    return inputs, sources, roster, text


def opinion(text, stance):
    return {"stance": stance, "reason": "Fixture rationale.",
            "evidence_gap": "Missing fixture measurement." if stance == "insufficient" else None,
            "spans": [] if stance == "insufficient" else [{"source_ref": "r1", "passage_locator": "fixture line one",
                                                          "start_offset": 0, "end_offset": len(text), "quote": text}]}


def replies(ledger, packets, text):
    entry = ledger["domains"]["technology"]
    forms = {}
    for k, stance in (("first", "support"), ("second", "insufficient")):
        assignment = entry["packets"][k]
        form = {"packet_id": assignment["packet_id"], "packet_sha256": assignment["packet_sha256"],
                "person_id": assignment["person_id"], "submitted_at": "2026-12-05T06:00:00Z",
                "no_ares_or_peer_outputs_seen": True,
                "cases": [{"review_case_id": packets[f"technology-{k}.json"]["cases"][0]["review_case_id"],
                           **opinion(text, stance)}]}
        forms[k] = form, "a"*64 if k == "first" else "b"*64
    return {"technology": forms}


def test_separates_peer_packets_and_only_uses_explicit_adjudication(tmp_path):
    inputs, sources, roster, text = case_fixture(tmp_path)
    ledger, packets = prepare(inputs, sources, roster)
    verify_catalogs(ledger, tmp_path, tmp_path)
    first, second = (packets[f"technology-{k}.json"] for k in ("first", "second"))
    assert first["packet_id"] != second["packet_id"]
    assert first["cases"][0]["review_case_id"] != second["cases"][0]["review_case_id"]
    assert set(first["cases"][0]) == {"domain", "claim", "allowed_context", "references", "review_case_id"}
    assert "never share" not in str(packets) and "credential" not in str(packets)
    prior, adjudicator = adjudication_packets(ledger, replies(ledger, packets, text), tmp_path)
    case = adjudicator["technology.json"]["cases"][0]
    assert not case["initial_agreement"]
    assert [case[k]["stance"] for k in ("first_assessment", "second_assessment")] == ["support", "insufficient"]
    record = prior["domains"]["technology"]
    submission = {
        "packet_id": record["packet_id"], "packet_sha256": record["packet_sha256"], "person_id": "p2",
        "submitted_at": "2026-12-05T08:00:00Z", "no_ares_outputs_seen": True,
        "cases": [{"case_id": "case", "adjudication_id": "decision-1", **opinion(text, "contradiction")}],
    }
    [gold] = finalize(ledger, prior, {"technology": (submission, "c"*64)}, tmp_path)
    assert gold["stance"] == "contradiction"
    assert gold["independent_stances"] == {"p0": "support", "p1": "insufficient"}
    assert gold["spans"][0]["quote"] == text
    assert gold["spans"][0]["source_archive_sha256"] == sources["case"]["references"][0]["source_archive_sha256"]
    submission["submitted_at"] = "2026-12-05T05:00:00Z"
    with pytest.raises(ValueError, match="must follow both"):
        finalize(ledger, prior, {"technology": (submission, "d"*64)}, tmp_path)


def test_refuses_ineligible_roster_incomplete_and_reused_responses(tmp_path):
    inputs, sources, roster, text = case_fixture(tmp_path)
    aliased = copy.deepcopy(roster)
    aliased["technology"]["second"]["person_id"] = "P0"
    with pytest.raises(ValueError, match="must be distinct"):
        prepare(inputs, sources, aliased)
    ledger, packets = prepare(inputs, sources, roster)
    submissions = replies(ledger, packets, text)
    submissions["technology"]["second"] = submissions["technology"]["first"]
    with pytest.raises(ValueError, match="Unmatched response"):
        adjudication_packets(ledger, submissions, tmp_path)
    submissions = replies(ledger, packets, text)
    submissions["technology"]["second"][0]["cases"] = []
    with pytest.raises(ValueError, match="Incomplete reviewer response"):
        adjudication_packets(ledger, submissions, tmp_path)


def test_blocks_unapproved_source_wrong_unicode_span_and_archive_tampering(tmp_path):
    inputs, sources, roster, text = case_fixture(tmp_path)
    ledger, packets = prepare(inputs, sources, roster)
    forms = replies(ledger, packets, text)
    span = forms["technology"]["first"][0]["cases"][0]["spans"][0]
    span["source_ref"] = "not offered"
    with pytest.raises(ValueError, match="outside the approved article list"):
        adjudication_packets(ledger, forms, tmp_path)
    span["source_ref"] = "r1"
    span["end_offset"] -= 1
    with pytest.raises(ValueError, match="quotation does not match"):
        adjudication_packets(ledger, forms, tmp_path)
    (next(tmp_path.glob("*.archive"))).write_bytes(b"wrong archive")
    with pytest.raises(ValueError, match="source integrity failure"):
        verify_catalogs(ledger, tmp_path, tmp_path)
