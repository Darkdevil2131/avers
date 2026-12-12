import copy
import json

import pytest

from ares.tools_v2 import execute_scientific_tool
from test_research import KEYS, client, project


PROPORTION = "compare_independent_proportions"
BACKDOOR = "check_backdoor_adjustment"


def berkeley():
    # Real historical counts from R datasets::UCBAdmissions, Department A, not synthetic science.
    # Bickel et al. (1975), doi:10.1126/science.187.4175.398. The fixture exercises
    # conditional binomial arithmetic, not an empirical independence or causal claim.
    return {
        "group_a": {"events": 89, "trials": 108},
        "group_b": {"events": 512, "trials": 825},
        "study_reference": "doi:10.1126/science.187.4175.398; UCBAdmissions Department A",
        "assumptions": {
            "independent_groups": True,
            "independent_observations": True,
            "common_binary_definition_and_follow_up": True,
        },
    }


def graph(edges, adjusted=(), observed=("X", "Y", "C", "M", "K")):
    # Synthetic graph fixtures only: tests of graph logic, not scientific results.
    return {
        "strategy": "backdoor",
        "nodes": ["X", "Y", "C", "M", "K"],
        "edges": [{"source": a, "target": b} for a, b in edges],
        "exposure": "X",
        "outcome": "Y",
        "observed": list(observed),
        "adjusted": list(adjusted),
        "study_reference": "Graph logic test fixture only",
        "assumptions": {
            "graph_defended_by_study_knowledge": True,
            "positivity_for_target": True,
            "consistency_for_target": True,
            "meaningful_temporal_order": True,
        },
    }


def test_public_counts_through_authenticated_route_and_audit(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    path = f"/projects/{pid}/tools/{PROPORTION}"
    inputs = berkeley()
    response = api.post(path, json={"parameters": inputs}).raise_for_status().json()
    result = response["result"]
    assert result["status"] == "descriptive_comparison"
    assert result["difference_a_minus_b"] == pytest.approx(89/108 - 512/825, abs=1e-12)
    assert (result["lower_95"], result["upper_95"]) == pytest.approx(
        (0.11473991714662593, 0.2725027804206446), abs=1e-12)
    assert result["review_required"] is True
    caps = api.get("/capabilities").raise_for_status().json()
    spec = caps[PROPORTION]
    assert caps["binomial_interval"]["version"] == "1"
    assert spec["deterministic"] is True
    assert spec["version"] == response["version"]
    assert spec["method_reference"] == response["provenance"]["method_reference"]
    assert spec["input_schema"]["additionalProperties"] is False
    assert response["provenance"]["assumption_source"] == "caller_attested_not_verified"
    events = api.get(f"/projects/{pid}/audit").raise_for_status().json()
    events = [e for e in events if e["action"] == "tool_executed"]
    assert len(events) == 1
    event = json.loads(events[0]["detail"])
    assert event["output"] == result and event["provenance"] == response["provenance"]
    assert "input" not in event and inputs["study_reference"] not in events[0]["detail"]
    user = {"Authorization": "Bearer " + KEYS["bob"]}
    assert api.post(path, json={"parameters": inputs}, headers=user).status_code == 404
    api.put(f"/projects/{pid}/members", json={"username": "bob", "role": "viewer"}).raise_for_status()
    assert api.post(path, json={"parameters": inputs}, headers=user).status_code == 404
    inputs["group_a"]["events"] = 109
    assert api.post(path, json={"parameters": inputs}).status_code == 422
    events_after = api.get(f"/projects/{pid}/audit").raise_for_status().json()
    assert sum(e["action"] == "tool_executed" for e in events_after) == 1


@pytest.mark.parametrize("bad", (True, "89", 89.0, -1, 10**10, 109))
def test_proportion_rejects_type_range_and_denominator_errors(bad):
    inputs = berkeley()
    inputs["group_a"]["events"] = bad
    with pytest.raises(ValueError):
        execute_scientific_tool(PROPORTION, inputs)


def test_refuses_paired_observations_and_does_not_echo_unknown_inputs():
    inputs = berkeley()
    inputs["assumptions"]["independent_observations"] = False
    with pytest.raises(ValueError, match="prerequisites"):
        execute_scientific_tool(PROPORTION, inputs)
    inputs["extra-private-data"] = "private data never repeated in error"
    with pytest.raises(ValueError) as exc:
        execute_scientific_tool(PROPORTION, inputs)
    assert "private" not in str(exc.value)


def test_dag_through_same_route_is_structural_not_a_causal_conclusion(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    path = f"/projects/{pid}/tools/{BACKDOOR}"
    inputs = graph([("C", "X"), ("C", "Y"), ("X", "Y")], ("C",))
    valid = api.post(path, json={"parameters": inputs}).raise_for_status().json()
    assert valid["result"]["status"] == "passes_graphical_check_only"
    assert valid["result"]["causal_estimate"] is None
    assert valid["result"]["review_required"] is True
    inputs["assumptions"]["positivity_for_target"] = False
    invalid = api.post(path, json={"parameters": inputs}).raise_for_status().json()
    assert invalid["result"]["status"] == "identification_not_established"
    assert "positivity_for_target_not_attested" in invalid["result"]["reasons"]
    assert invalid["provenance"]["input_sha256"] != valid["provenance"]["input_sha256"]


@pytest.mark.parametrize(("edges", "adjusted", "observed", "expected_reason"), [
    ([("C", "X"), ("C", "Y")], (), ("X", "Y", "C"), "unblocked_backdoor_path_given_proposed_adjustment"),
    ([("C", "X"), ("C", "Y")], ("C",), ("X", "Y"), "adjustment_includes_unobserved_nodes"),
    ([("X", "M"), ("M", "Y")], ("M",), ("X", "Y", "M"), "adjustment_includes_exposure_descendants"),
    ([("C", "X"), ("C", "M"), ("K", "M"), ("K", "Y")],
     ("M",), ("X", "Y", "C", "M", "K"), "unblocked_backdoor_path_given_proposed_adjustment"),
])
def test_rejects_unblocked_confounder_unobserved_node_descendant_or_opened_collider(edges, adjusted, observed, expected_reason):
    result, _ = execute_scientific_tool(BACKDOOR, graph(edges, adjusted, observed))
    assert result["status"] == "identification_not_established"
    assert expected_reason in result["reasons"]
    assert result["causal_estimate"] is None


def test_unconditioned_collider_is_closed_and_cyclic_graph_is_rejected():
    inputs = graph([("C", "X"), ("C", "M"), ("K", "M"), ("K", "Y")])
    result, provenance = execute_scientific_tool(BACKDOOR, inputs)
    assert result["status"] == "passes_graphical_check_only"
    assert execute_scientific_tool(BACKDOOR, copy.deepcopy(inputs))[1] == provenance
    inputs["edges"].append({"source": "M", "target": "C"})
    with pytest.raises(ValueError, match="directed cycle"):
        execute_scientific_tool(BACKDOOR, inputs)
