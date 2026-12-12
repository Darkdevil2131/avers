"""Software-contract tests only; these are not scientific evaluations."""

from copy import deepcopy
from hashlib import sha256

import pytest

from ares.hypothesis_review import review_proposal
from ares.replay import FORMAT, replay_markdown


def fixture():
    body = "A measurement was recorded in the original example."
    citation = dict(
        label="S1", source_id="s", quote=body, start_offset=0, end_offset=len(body),
        digest=sha256(body.encode()).hexdigest(),
        source_trace=dict(status="open_archive", original_verified=True, archive_sha256="a"*64),
    )
    proposal = dict(
        citation="S1", source_id="s", basis_quote=body, statement="A candidate.", mechanism="Unspecified.",
        experiment_plan={"design": "Replication", "sample_size": 10, "controls": "A recorded candidate."},
    )
    return proposal, citation


def test_exact_anchor_does_not_verify_designed_or_executed_experiment():
    proposal, citation = fixture()
    review = review_proposal(proposal, [citation])
    assert review["anchors"] == [dict(
        citation="S1", source_id="s", snapshot_sha256=citation["digest"],
        archive_sha256="a"*64, start_offset=0, end_offset=len(citation["quote"]),
    )]
    assert review["status"] == "human_review_required"
    assert review["hypothesis"]["falsifier"] == "not_recorded"
    assert review["experiment"]["design"] == "recorded_unverified"
    assert review["experiment"]["justified_decision_threshold_and_power"] == "review_required"
    assert "sample_size" not in review["experiment"]
    assert not review["experiment"]["executed"]
    assert not review["scientifically_validated"]


@pytest.mark.parametrize("failure", ["no_original", "abstract", "quote", "offset", "ambiguous", "second_anchor"])
def test_review_fails_closed_when_any_anchor_is_unresolved(failure):
    proposal, citation = fixture()
    if failure == "no_original":
        citation["source_trace"]["original_verified"] = False
    elif failure == "abstract":
        citation["abstract_ranges"] = [[0, 4]]
    elif failure == "quote":
        proposal["basis_quote"] += " altered"
    elif failure == "offset":
        proposal.update(start_offset=1, end_offset=10)
    elif failure == "ambiguous":
        citation["quote"] *= 2
        citation["end_offset"] *= 2
    else:
        proposal["evidence_refs"] = [dict(citation="S2", source_id="other", statement="Evidence elsewhere.")]
    assert review_proposal(proposal, [citation])["evidence_status"] == "original_anchors_unresolved"
    assert not review_proposal(proposal, [citation])["anchors"]


def test_replay_rejects_claim_of_completed_experiment():
    proposal, citation = fixture()
    candidate = deepcopy(proposal)
    candidate["design_review"] = review_proposal(proposal, [citation])
    candidate["design_review"]["experiment"]["executed"] = True
    replay = dict(format=FORMAT, report=dict(hypotheses=[candidate], citations=[citation]),
                  sources={"s": dict(text=citation["quote"], digest=citation["digest"])})
    with pytest.raises(ValueError, match="hypothesis design review"):
        replay_markdown(replay)
