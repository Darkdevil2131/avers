"""Review prerequisites for existing proposals. Never design or execute experiments."""

from dataclasses import asdict, dataclass
from typing import Literal

POLICY = "hypothesis-prerequisites-v1"

Check = Literal["recorded_unverified", "review_required", "not_recorded"]


@dataclass(frozen=True)
class Anchor:
    citation: str
    source_id: str
    snapshot_sha256: str
    archive_sha256: str
    start_offset: int
    end_offset: int


def _sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _recorded(value) -> Check:
    return "recorded_unverified" if isinstance(value, str) and value.strip() else "not_recorded"


def _locate(reference, citation, quote):
    if not citation or citation.get("source_id") != reference.get("source_id"):
        return None
    trace = citation.get("source_trace") or {}
    body = citation.get("quote")
    offset = citation.get("start_offset")
    if (
        not trace.get("original_verified")
        or trace.get("status") not in {"open_archive", "project_original"}
        or not _sha256(trace.get("archive_sha256"))
        or not _sha256(citation.get("digest"))
        or not isinstance(body, str)
        or type(offset) is not int
        or offset < 0
        or citation.get("end_offset") != offset + len(body)
        or not isinstance(quote, str)
        or not 20 <= len(quote) <= 2000
    ):
        return None
    if "start_offset" in reference or "end_offset" in reference:
        start, end = reference.get("start_offset"), reference.get("end_offset")
        if (type(start) is not int or type(end) is not int
                or not offset <= start < end <= offset + len(body)
                or body[start-offset:end-offset] != quote):
            return None
    else:
        index = body.find(quote)
        if index < 0 or body.find(quote, index + 1) >= 0:
            return None
        start, end = offset + index, offset + index + len(quote)
    if any(left < end and start < right for left, right in citation.get("abstract_ranges", [])):
        return None
    return Anchor(citation["label"], citation["source_id"], citation["digest"],
                  trace["archive_sha256"], start, end)


def review_proposal(proposal, citations):
    """Return review-only prerequisites with no inferred settings or claims."""
    by_label = {citation["label"]: citation for citation in citations}
    anchor = _locate(proposal, by_label.get(proposal.get("citation")), proposal.get("basis_quote"))
    references = proposal.get("evidence_refs", [])
    anchors = []
    if anchor:
        anchors.append(anchor)
        # Every declared additional basis must resolve; don't silently report
        # a multi-source proposal as grounded after dropping a failed anchor.
        for reference in references:
            item = _locate(reference, by_label.get(reference.get("citation")), reference.get("statement"))
            if item is None:
                anchors = []
                break
            if item not in anchors:
                anchors.append(item)
    experiment = proposal.get("experiment_plan") or {}
    return {
        "policy": POLICY,
        "status": "human_review_required",
        "evidence_status": "exact_original_anchors" if anchors else "original_anchors_unresolved",
        "anchors": [asdict(item) for item in anchors],
        "hypothesis": {
            "statement": _recorded(proposal.get("statement")),
            "mechanism": _recorded(proposal.get("mechanism")),
            "falsifier": _recorded(proposal.get("falsification")),
            "discriminating_prediction": "review_required",
        },
        "experiment": {
            "design": _recorded(experiment.get("design")),
            "controls": _recorded(experiment.get("controls")),
            "measurement_and_independent_units": "review_required",
            "justified_decision_threshold_and_power": "review_required",
            "safety_and_permissions": "review_required",
            "executed": False,
        },
        "scientifically_validated": False,
    }
