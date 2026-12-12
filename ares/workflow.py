"""Local LangGraph stages for a queued, worker-owned research run."""
from typing import Callable, NotRequired, TypedDict

from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context

from .research_executive import Stage

POLICY = "langgraph-evidence-v4"
Passages = tuple[list[dict], dict]
Assessment = tuple[list[dict], dict, list[dict], dict]


class Discovery(TypedDict):
    inference: dict
    proposals: list[dict]
    rejected: list[dict]


class Synthesis(TypedDict):
    comparison: dict
    summary: str


class EvidenceState(TypedDict):
    passages: NotRequired[Passages | None]
    findings: NotRequired[list[dict] | None]
    evidence: NotRequired[Assessment | None]
    specialist: NotRequired[dict]
    provenance_critic: NotRequired[dict]
    screening: NotRequired[dict | None]
    discovery: NotRequired[Discovery]
    synthesis: NotRequired[Synthesis]
    planned_stages: list[Stage]
    completed_stages: list[Stage]


def run_evidence_workflow(
    gather: Callable[[], Passages | None],
    extract: Callable[[Passages], list[dict]],
    review: Callable[[Passages, list[dict]], Assessment],
    adapt: Callable[[Assessment], Assessment | None],
    *,
    external: bool,
    owned: Callable[[], bool],
    record: Callable[[Stage], None],
    ready: Callable[[Assessment], bool] | None = None,
    screen: Callable[[Assessment], dict] | None = None,
    specialize: Callable[[Assessment], dict] | None = None,
    challenge: Callable[[Assessment, dict], dict] | None = None,
    discover: Callable[[Assessment], Discovery] | None = None,
    evidence_only: bool = False,
    synthesize: Callable[[Assessment, Discovery], Synthesis] | None = None,
) -> EvidenceState | None:
    """Orchestrate existing responsibilities without moving authority into graph state."""
    if challenge is not None and specialize is None:
        raise ValueError("Provenance challenge requires specialist output")
    if synthesize is not None and discover is None:
        raise ValueError("Synthesis requires investigation output")

    def require_passages(state: EvidenceState) -> Passages:
        passages = state.get("passages")
        if passages is None:
            raise ValueError("Passage retrieval must complete first")
        return passages

    def require_findings(state: EvidenceState) -> list[dict]:
        findings = state.get("findings")
        if findings is None:
            raise ValueError("Finding extraction must complete first")
        return findings

    def require_evidence(state: EvidenceState) -> Assessment:
        evidence = state.get("evidence")
        if evidence is None:
            raise ValueError("Evidence review must complete first")
        return evidence

    def gather_stage(_state: EvidenceState) -> dict:
        return {"passages": gather()}

    def extraction_stage(state: EvidenceState) -> dict:
        return {"findings": extract(require_passages(state))}

    def review_stage(state: EvidenceState) -> dict:
        return {"evidence": review(require_passages(state), require_findings(state))}

    def follow_up_stage(state: EvidenceState) -> dict:
        return {"evidence": adapt(require_evidence(state))}

    stages: list[tuple[Stage, Callable[[EvidenceState], dict]]] = [
        ("gather_evidence", gather_stage),
        ("extract_findings", extraction_stage),
        ("critique_evidence", review_stage),
    ]
    if external:
        stages.append(("follow_up", follow_up_stage))
    if specialize is not None:
        stages.append(("verify_domain_context", lambda s: {"specialist": specialize(require_evidence(s))}))
    if challenge is not None:
        stages.append(("challenge_domain_provenance",
                       lambda s: {"provenance_critic": challenge(require_evidence(s), s["specialist"])}))
    if ready is not None:
        stages.append(("publish_evidence_ready",
                       lambda s: {} if ready(require_evidence(s)) else {"evidence": None}))
    if screen is not None:
        stages.append(("screen_claim", lambda s: {"screening": screen(require_evidence(s))}))
    if discover is not None:
        stages.append(("investigate_hypotheses", lambda s: {"discovery": discover(require_evidence(s))}))
    if synthesize is not None:
        stages.append(("synthesize_report",
                       lambda s: {"synthesis": synthesize(require_evidence(s), s["discovery"])}))

    required_outputs = {
        "gather_evidence": "passages", "extract_findings": "findings",
        "critique_evidence": "evidence", "follow_up": "evidence",
        "verify_domain_context": "specialist", "challenge_domain_provenance": "provenance_critic",
        "screen_claim": "screening", "investigate_hypotheses": "discovery",
        "synthesize_report": "synthesis",
    }

    def guarded(stage: Stage, invoke: Callable[[EvidenceState], dict]):
        def run(state: EvidenceState) -> dict:
            if not owned():
                return {"evidence": None}
            result = invoke(state)
            required = required_outputs.get(stage)
            if (not owned() or (required is not None and result.get(required) is None)
                    or ("evidence" in result and result["evidence"] is None)):
                return {"evidence": None}
            # Preserve the public progress event contract. The execution audit
            # additionally tracks fences and evidence-only bookkeeping stages.
            if stage != "publish_evidence_ready" and (stage != "investigate_hypotheses" or not evidence_only):
                record(stage)
            return dict(result, completed_stages=[*state["completed_stages"], stage])
        return run

    builder = StateGraph(EvidenceState)
    planned_stages = [name for name, _ in stages]
    for position, (stage, invoke) in enumerate(stages):
        builder.add_node(stage, guarded(stage, invoke))
        if position:
            predecessor = planned_stages[position - 1]
            builder.add_conditional_edges(
                predecessor,
                lambda s, n=position, target=stage: target if len(s["completed_stages"]) == n else END,
                [stage, END],
            )
    builder.add_edge(START, planned_stages[0])
    builder.add_edge(planned_stages[-1], END)
    with tracing_context(enabled=False):
        result = builder.compile().invoke(
            {"planned_stages": planned_stages, "completed_stages": []}, config={"recursion_limit": 14},
        )
    if owned() and result.get("evidence") is not None and result["completed_stages"] == planned_stages:
        return result
    return None
