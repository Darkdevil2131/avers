from ares.research_gaps import evidence_next_steps
from ares.report_export import export_markdown


def test_missing_evidence_and_incomplete_search_do_not_imply_contradiction():
    steps = evidence_next_steps(
        {"observations": [], "required_conditions": ["temperature", "relative_humidity"], "study_identifiers": 0},
        {"potential_disagreements": []}, {"bounded": True, "errors": []}, None,
    )
    assert [step["code"] for step in steps] == ["no_candidate", "incomplete_collection", "claim_unresolved"]
    assert "temperature, relative humidity" in steps[0]["action"]
    assert steps[0]["citations"] == []
    assert "does not establish a scientific verdict" in steps[-1]["observed"]
    assert "Evidence gaps and next actions" in export_markdown("report", {"evidence_next_steps": steps}, [])


def test_potential_disagreement_keeps_both_citations():
    steps = evidence_next_steps(
        {"observations": [{"citation": "S1"}], "required_conditions": [], "study_identifiers": 1},
        {"potential_disagreements": [{"left": "S1", "right": "S2"}]}, {"bounded": False, "errors": []}, None,
    )
    assert steps[1]["citations"] == ["S1", "S2"]
    assert "not a verified contradiction" in steps[1]["observed"]
