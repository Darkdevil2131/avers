"""Local LangGraph stages for a queued, worker-owned research run."""
from typing import Callable, NotRequired, TypedDict

from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context

POLICY = "langgraph-evidence-v3"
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
    external: bool
    passages: NotRequired[Passages | None]
    findings: NotRequired[list[dict] | None]
    evidence: NotRequired[Assessment | None]
    specialist: NotRequired[dict]
    provenance_critic: NotRequired[dict]
    screening: NotRequired[dict | None]
    discovery: NotRequired[Discovery]
    synthesis: NotRequired[Synthesis]


def run_evidence_workflow(
    gather: Callable[[], Passages | None],
    extract: Callable[[Passages], list[dict]],
    review: Callable[[Passages, list[dict]], Assessment],
    adapt: Callable[[Assessment], Assessment | None],
    *,
    external: bool,
    owned: Callable[[], bool],
    record: Callable[[str], None],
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
    def gather_stage(_state):
        passages = gather() if owned() else None
        if passages is not None and owned():
            record("gather_evidence")
            return {"passages": passages}
        return {"passages": None, "evidence": None}

    def extraction_stage(state):
        if not owned():
            return {"findings": None, "evidence": None}
        findings = extract(state["passages"])
        if owned():
            record("extract_findings")
            return {"findings": findings}
        return {"findings": None, "evidence": None}

    def review_stage(state):
        if not owned():
            return {"evidence": None}
        evidence = review(state["passages"], state["findings"])
        if owned():
            record("critique_evidence")
            return {"evidence": evidence}
        return {"evidence": None}

    def follow_up_stage(state):
        if not owned():
            return {"evidence": None}
        evidence = adapt(state["evidence"])
        if evidence is not None and owned():
            record("follow_up")
            return {"evidence": evidence}
        return {"evidence": None}

    def specialize_stage(state):
        if not owned():
            return {"evidence": None}
        specialist = specialize(state["evidence"])
        if not owned():
            return {"evidence": None}
        record("verify_domain_context")
        return {"specialist": specialist}

    def challenge_stage(state):
        if not owned():
            return {"evidence": None}
        result = challenge(state["evidence"], state["specialist"])
        if not owned():
            return {"evidence": None}
        record("challenge_domain_provenance")
        return {"provenance_critic": result}

    def ready_stage(state):
        if not owned() or not ready(state["evidence"]):
            return {"evidence": None}
        return {}

    def screen_stage(state):
        if not owned():
            return {"evidence": None}
        screening = screen(state["evidence"])
        if not owned():
            return {"evidence": None}
        record("screen_claim")
        return {"screening": screening}

    def discovery_stage(state):
        if not owned():
            return {"evidence": None}
        discovery = discover(state["evidence"])
        if not owned():
            return {"evidence": None}
        if not evidence_only:
            record("investigate_hypotheses")
        return {"discovery": discovery}

    def synthesis_stage(state):
        if not owned():
            return {"evidence": None}
        synthesis = synthesize(state["evidence"], state["discovery"])
        if not owned():
            return {"evidence": None}
        record("synthesize_report")
        return {"synthesis": synthesis}

    def next_stage(state, candidate):
        return candidate if state.get("evidence") is not None else END

    builder = StateGraph(EvidenceState)
    builder.add_node("gather_evidence", gather_stage)
    builder.add_node("extract_findings", extraction_stage)
    builder.add_node("critique_evidence", review_stage)
    builder.add_node("follow_up", follow_up_stage)
    builder.add_edge(START, "gather_evidence")
    builder.add_conditional_edges("gather_evidence", lambda s: END if s["passages"] is None else "extract_findings",
                                  ["extract_findings", END])
    builder.add_conditional_edges("extract_findings", lambda s: END if s["findings"] is None else "critique_evidence",
                                  ["critique_evidence", END])
    later = [("verify_domain_context", specialize_stage, specialize),
             ("challenge_domain_provenance", challenge_stage, challenge),
             ("publish_evidence_ready", ready_stage, ready), ("screen_claim", screen_stage, screen), ("investigate_hypotheses", discovery_stage, discover),
             ("synthesize_report", synthesis_stage, synthesize)]
    later = [(name, handler) for name, handler, callback in later if callback is not None]
    first_later = later[0][0] if later else END
    builder.add_conditional_edges("critique_evidence",
                                  lambda s: next_stage(s, "follow_up" if s["external"] else first_later),
                                  list(dict.fromkeys(["follow_up", first_later, END])))
    previous = "follow_up"
    for name, handler in later:
        builder.add_node(name, handler)
        builder.add_conditional_edges(previous, lambda s, target=name: next_stage(s, target),
                                      [name, END])
        previous = name
    builder.add_edge(previous, END)
    with tracing_context(enabled=False):
        result = builder.compile().invoke({"external": external}, config={"recursion_limit": 14})
    return result if result.get("evidence") is not None and owned() else None
