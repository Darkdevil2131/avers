"""Bounded deterministic tools for explicitly requested, human-reviewed analysis."""

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Annotated, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .tools import binomial_interval

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,31}$")]
StudyReference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class BinomialGroup(StrictModel):
    events: int = Field(ge=0, le=10**9)
    trials: int = Field(ge=1, le=10**9)


class ProportionAssumptions(StrictModel):
    independent_groups: bool
    independent_observations: bool
    common_binary_definition_and_follow_up: bool


class ProportionDifference(StrictModel):
    group_a: BinomialGroup
    group_b: BinomialGroup
    assumptions: ProportionAssumptions
    study_reference: StudyReference


class ProportionResult(StrictModel):
    status: Literal["descriptive_comparison"]
    proportion_a: float
    proportion_b: float
    difference_a_minus_b: float
    lower_95: float
    upper_95: float
    review_required: Literal[True] = True


class CausalAssumptions(StrictModel):
    graph_defended_by_study_knowledge: bool
    positivity_for_target: bool
    consistency_for_target: bool
    meaningful_temporal_order: bool


class DirectedEdge(StrictModel):
    source: Identifier
    target: Identifier


class BackdoorInput(StrictModel):
    strategy: Literal["backdoor"]
    nodes: list[Identifier] = Field(min_length=2, max_length=64)
    edges: list[DirectedEdge] = Field(max_length=256)
    exposure: Identifier
    outcome: Identifier
    observed: list[Identifier] = Field(min_length=2, max_length=64)
    adjusted: list[Identifier] = Field(max_length=62)
    assumptions: CausalAssumptions
    study_reference: StudyReference


class BackdoorResult(StrictModel):
    status: Literal["passes_graphical_check_only", "identification_not_established"]
    reasons: list[str]
    causal_estimate: None = None
    review_required: Literal[True] = True


@dataclass(frozen=True)
class ScientificSpec:
    input_model: type[StrictModel]
    result_model: type[StrictModel]
    run: Callable[[StrictModel], StrictModel]
    title: str
    formula: str
    method_reference: str
    assumptions: tuple[str, ...]
    limitations: tuple[str, ...]
    version: str = "2.0.0"

    def metadata(self):
        return {
            "version": self.version,
            "input": self.title,
            "output": self.result_model.__name__,
            "input_schema": self.input_model.model_json_schema(),
            "result_schema": self.result_model.model_json_schema(),
            "formula": self.formula,
            "method_reference": self.method_reference,
            "assumptions": list(self.assumptions),
            "limitations": list(self.limitations),
            "deterministic": True,
            "execution": "explicit_authenticated_request",
        }


def _proportion_difference(body: ProportionDifference):
    if not all(body.assumptions.model_dump().values()):
        raise ValueError("Tool prerequisites not met: independent groups, independent observations and matched endpoint/time are required")
    a = binomial_interval(body.group_a.events, body.group_a.trials)
    b = binomial_interval(body.group_b.events, body.group_b.trials)
    pa, pb = a["proportion"], b["proportion"]
    diff = pa - pb
    # Newcombe 1998, independent proportions, method 10 (Wilson limits).
    lower = diff - math.hypot(pa - a["lower_95"], b["upper_95"] - pb)
    upper = diff + math.hypot(a["upper_95"] - pa, pb - b["lower_95"])
    return ProportionResult(status="descriptive_comparison", proportion_a=pa, proportion_b=pb,
                            difference_a_minus_b=diff, lower_95=max(-1.0, lower), upper_95=min(1.0, upper))


def _reachable(starts, graph):
    reached = set(starts)
    todo = list(reached)
    while todo:
        for node in graph[todo.pop()]:
            if node not in reached:
                reached.add(node)
                todo.append(node)
    return reached


def _check_backdoor(body: BackdoorInput):
    nodes, observed, adjusted = set(body.nodes), set(body.observed), set(body.adjusted)
    x, y = body.exposure, body.outcome
    if any(len(unique) != len(raw) for unique, raw in (
        (nodes, body.nodes), (observed, body.observed), (adjusted, body.adjusted)
    )):
        raise ValueError("DAG node, observed and adjustment lists must each be unique")
    if x == y or not {x, y} <= observed <= nodes or not adjusted <= nodes or {x, y} & adjusted:
        raise ValueError("Require distinct observed exposure and outcome, and disjoint declared adjustment nodes")
    edges = {(e.source, e.target) for e in body.edges}
    if len(edges) != len(body.edges):
        raise ValueError("DAG edges must be unique")
    children = {n: set() for n in nodes}
    original_parents = {n: set() for n in nodes}
    backdoor_parents = {n: set() for n in nodes}
    for a, b in edges:
        if a not in nodes or b not in nodes or a == b:
            raise ValueError("Each edge must join two distinct declared DAG nodes")
        children[a].add(b)
        original_parents[b].add(a)
        if a != x:  # Cut arrows out of exposure, not into it.
            backdoor_parents[b].add(a)

    incoming = {n: len(parents) for n, parents in original_parents.items()}
    root_nodes = [n for n in nodes if incoming[n] == 0]
    visited = 0
    while root_nodes:
        visited += 1
        for child in children[root_nodes.pop()]:
            incoming[child] -= 1
            if incoming[child] == 0:
                root_nodes.append(child)
    if visited != len(nodes):
        raise ValueError("Causal graph contains a directed cycle")

    reasons = [key + "_not_attested" for key, value in body.assumptions.model_dump().items()
               if value is not True]
    if not adjusted <= observed:
        reasons.append("adjustment_includes_unobserved_nodes")
    if adjusted & _reachable({x}, children):
        reasons.append("adjustment_includes_exposure_descendants")

    # d-separation via the undirected moral graph on ancestors of X, Y and Z.
    ancestral = _reachable({x, y, *adjusted}, backdoor_parents)
    moral = {n: set() for n in ancestral}
    for child in ancestral:
        parents = backdoor_parents[child]
        for a in parents:
            moral[a].add(child)
            moral[child].add(a)
            moral[a].update(parents - {a})
    blocked = {n: adjacent - adjusted for n, adjacent in moral.items() if n not in adjusted}
    if y in _reachable({x}, blocked):
        reasons.append("unblocked_backdoor_path_given_proposed_adjustment")
    return BackdoorResult(
        status="identification_not_established" if reasons else "passes_graphical_check_only",
        reasons=reasons or ["conditional_on_user_supplied_graph_and_assumptions_not_verified"],
    )


SCIENTIFIC_TOOLS = {
    "compare_independent_proportions": ScientificSpec(
        input_model=ProportionDifference, result_model=ProportionResult, run=_proportion_difference,
        title="Two groups of event/trial counts with explicitly declared assumptions",
        formula="newcombe-1998-independent-method-10-wilson-95",
        method_reference="https://pubmed.ncbi.nlm.nih.gov/9595617/",
        assumptions=("Groups and binary observations are independent", "Outcome definition and follow-up match"),
        limitations=("Unadjusted association, not a causal estimate or treatment recommendation",
                     "Does not accept paired, clustered, or time-to-event data", "Assumptions are caller attestations"),
    ),
    "check_backdoor_adjustment": ScientificSpec(
        input_model=BackdoorInput, result_model=BackdoorResult, run=_check_backdoor,
        title="Declared causal DAG, observed variables and proposed backdoor adjustment set",
        formula="pearl-1995-backdoor-d-separation-ancestral-moral-v1",
        method_reference="https://doi.org/10.1093/biomet/82.4.669",
        assumptions=("Caller defends a complete target-specific DAG, temporal ordering, positivity and consistency",),
        limitations=("No adjustment suggestions or causal estimate", "No validation of the supplied graph or study design",
                     "Only a graphical check of the proposed backdoor strategy"),
    ),
}


def execute_scientific_tool(name, parameters):
    """Validate and run a named tool; return a replay hash and assumption provenance."""
    spec = SCIENTIFIC_TOOLS.get(name)
    if spec is None:
        raise ValueError("Unknown scientific capability")
    try:
        inputs = spec.input_model.model_validate(parameters)
    except ValidationError as exc:
        # Do not echo potentially private inputs from Pydantic errors.
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        raise ValueError("Invalid scientific tool input: " + ", ".join(sorted({e["type"] for e in errors}))) from exc
    output = spec.run(inputs)
    # Revalidate serialized output so schema changes or faulty tool returns fail closed.
    result = spec.result_model.model_validate(output.model_dump()).model_dump()
    canonical = json.dumps(inputs.model_dump(), sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return result, {
        "version": spec.version,
        "formula": spec.formula,
        "method_reference": spec.method_reference,
        "input_sha256": hashlib.sha256(canonical).hexdigest(),
        "assumption_source": "caller_attested_not_verified",
        "assumptions": inputs.assumptions.model_dump(),
        "deterministic": True,
    }
