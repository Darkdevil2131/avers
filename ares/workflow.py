"""Local LangGraph stages for a queued, worker-owned research run."""
from typing import Callable, NotRequired, TypedDict

from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context

POLICY = "langgraph-evidence-v2"
Passages = tuple[list[dict], dict]
Assessment = tuple[list[dict], dict, list[dict], dict]


class EvidenceState(TypedDict):
    external: bool
    passages: NotRequired[Passages | None]
    findings: NotRequired[list[dict] | None]
    evidence: NotRequired[Assessment | None]


def run_evidence_workflow(
    gather: Callable[[], Passages | None],
    extract: Callable[[Passages], list[dict]],
    review: Callable[[Passages, list[dict]], Assessment],
    adapt: Callable[[Assessment], Assessment | None],
    *,
    external: bool,
    owned: Callable[[], bool],
    record: Callable[[str], None],
) -> Assessment | None:
    """Orchestrate existing responsibilities without moving authority into graph state."""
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
    builder.add_conditional_edges("critique_evidence",
                                  lambda s: "follow_up" if s["external"] and s["evidence"] is not None else END,
                                  ["follow_up", END])
    builder.add_edge("follow_up", END)
    with tracing_context(enabled=False):
        result = builder.compile().invoke({"external": external}, config={"recursion_limit": 8})
    return result.get("evidence")
