"""Versioned decision records for the fixed, worker-owned research graph."""

from typing import Literal, TypedDict

POLICY = "research-executive-v1"
MAX_RUN_SECONDS = 180
MAX_FOLLOW_UP_STAGES = 1

Stage = Literal[
    "gather_evidence", "extract_findings", "critique_evidence", "follow_up",
    "verify_domain_context", "challenge_domain_provenance", "publish_evidence_ready",
    "screen_claim", "investigate_hypotheses", "synthesize_report",
]

StopReason = Literal[
    "BUDGET_EXHAUSTED", "NO_CITABLE_EVIDENCE", "HUMAN_REVIEW_REQUIRED",
    "REVIEWED_ASSESSMENT_RECORDED",
]


class ExecutiveAudit(TypedDict):
    policy: str
    planned_stages: list[Stage]
    completed_stages: list[Stage]
    external_requested: bool
    max_run_seconds: int
    max_follow_up_stages: int
    follow_up_stages_run: int
    stop_reason: StopReason
    budget_exhausted: bool


def finish(
    plan: list[Stage], completed: list[Stage], *, external: bool, deadline_reached: bool,
    has_citable_evidence: bool, assessment: str,
) -> ExecutiveAudit:
    """Separate an execution stop from the scientific assessment.

    Neither completion of the graph nor a nonempty citation list grants a
    scientific conclusion. A reviewed assessment is recorded, not validated,
    by the controller.
    """
    if completed != plan:
        raise ValueError("Cannot publish an incomplete or out-of-order graph")
    follow_ups = completed.count("follow_up")
    if follow_ups > (MAX_FOLLOW_UP_STAGES if external else 0):
        raise ValueError("Follow-up stage exceeds the worker policy")
    reason: StopReason
    if deadline_reached:
        reason = "BUDGET_EXHAUSTED"
    elif assessment in {"supported", "contradicted"}:
        reason = "REVIEWED_ASSESSMENT_RECORDED"
    elif not has_citable_evidence:
        reason = "NO_CITABLE_EVIDENCE"
    else:
        reason = "HUMAN_REVIEW_REQUIRED"
    return {
        "policy": POLICY, "planned_stages": list(plan), "completed_stages": list(completed),
        "external_requested": external, "max_run_seconds": MAX_RUN_SECONDS,
        "max_follow_up_stages": MAX_FOLLOW_UP_STAGES if external else 0,
        "follow_up_stages_run": follow_ups, "stop_reason": reason,
        "budget_exhausted": deadline_reached,
    }
