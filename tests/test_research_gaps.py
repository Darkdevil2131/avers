from ares.research_gaps import evidence_next_steps
from ares.report_export import export_markdown


def test_missing_evidence_and_incomplete_search_do_not_imply_contradiction():
    steps = evidence_next_steps(
        {"observations": [], "required_conditions": ["temperature", "relative_humidity"], "study_identifiers": 0},
        {"potential_disagreements": []}, {"bounded": True, "errors": []}, None,
    )
    assert [step["code"] for step in steps] == ["no_candidate", "collection_budget_reached", "claim_unresolved"]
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


def test_provider_failure_has_its_own_caveat_and_pdf_note():
    from ares.draft_revision import _saved_review_notes

    provider_error = {"stage": "fulltext", "message": "internal provider detail"}
    steps = evidence_next_steps(
        {"observations": [], "required_conditions": [], "study_identifiers": 0},
        {"potential_disagreements": []}, {"bounded": True, "errors": [provider_error]}, None,
    )
    assert [s["code"] for s in steps] == [
        "no_candidate", "source_collection_failed", "collection_budget_reached", "claim_unresolved"]
    report = {"assessment": "inconclusive", "outdated_sources": [], "review_links_changed": False,
              "evidence_next_steps": steps}
    revision_text = "\n".join(_saved_review_notes(report))
    for step in steps:
        assert step["observed"] in revision_text
        assert step["action"] in revision_text
    assert provider_error["message"] not in revision_text
    report["review_links_changed"] = True
    assert "changed" in "\n".join(_saved_review_notes(report))
    assert steps[1]["observed"] not in "\n".join(_saved_review_notes(report))
