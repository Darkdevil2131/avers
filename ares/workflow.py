"""Local LangGraph wiring for ARES's existing evidence agents."""
from typing import Callable, NotRequired, TypedDict

from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context

POLICY = "langgraph-evidence-v1"
Assessment = tuple[list[dict], dict, list[dict], dict]
Stage = Callable[[], Assessment | None]
FollowUp = Callable[[Assessment], Assessment | None]


class EvidenceState(TypedDict):
    external: bool
    evidence: NotRequired[Assessment | None]


def run_evidence_workflow(initial: Stage, adapt: FollowUp, *, external: bool) -> Assessment | None:
    """Run at most two existing stages; the caller owns storage, leases and budgets."""
    def collect_and_assess(_state: EvidenceState):
        return {"evidence": initial()}

    def route(state: EvidenceState):
        return "follow_up" if state["external"] and state["evidence"] is not None else END

    def follow_up(state: EvidenceState):
        return {"evidence": adapt(state["evidence"])}

    builder = StateGraph(EvidenceState)
    builder.add_node("collect_and_assess", collect_and_assess)
    builder.add_node("follow_up", follow_up)
    builder.add_edge(START, "collect_and_assess")
    builder.add_conditional_edges("collect_and_assess", route, ["follow_up", END])
    builder.add_edge("follow_up", END)
    # Suppress LangSmith tracing even when the surrounding environment enables it.
    # The existing ARES event stream is the authoritative per-run audit trail.
    with tracing_context(enabled=False):
        return builder.compile().invoke({"external": external}, config={"recursion_limit": 5})["evidence"]
