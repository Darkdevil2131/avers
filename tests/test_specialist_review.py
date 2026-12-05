"""Software-policy fixtures, not scientific test data or an acceptance cohort."""
from ares import specialist_review as review
from ares.workflow import run_evidence_workflow


def entry(label, origin, quote, **extra):
    citation = {"label": label, "source_id": label, "origin": origin, "quote": quote,
                "start_offset": 10, "end_offset": 10 + len(quote), **extra}
    finding = {"citation": label, "source_id": label, "start_offset": 10,
               "end_offset": 10 + len(quote), "statement": quote}
    return citation, finding


def test_domain_routing_is_explicit_and_no_match_remains_unrouted():
    assert review.choose({"subject": "WASP-39b"}) == "space"
    assert review.choose({"subject": "Pervious concrete"}) == "technology_materials"
    assert review.choose({"subject": "Group A", "outcome": "sleep quality", "study_design": "survey"}) == "medicine_observational"
    assert review.choose({"subject": "Group A", "outcome": "sleep quality"}) is None
    assert review.choose({"subject": "General research"}) is None


def test_space_specialist_and_critic_separately_flag_different_instrument_and_shared_pointer():
    cite, finding = entry("S1", "ncbi_oai_fulltext",
                          "WASP-39b's carbon dioxide from NIRISS transmission spectroscopy.",
                          study_id="10.0000/fixture-one", digest="a", domain_archive_verified=True,
                          data_locations=[{"archive": "MAST", "programme": "42", "observation": "2",
                                           "archived_article_sha256": "a" * 64}])
    other, other_finding = entry("S2", "ncbi_oai_fulltext", finding["statement"],
                                 study_id="10.0000/fixture-two", digest="b", domain_archive_verified=True,
                                 data_locations=[{"archive": "MAST", "programme": "42", "observation": "2",
                                                  "archived_article_sha256": "b" * 64}])
    context = {"subject": "WASP-39b", "measurement": "MIRI", "variable": "CO2",
               "study_design": "transmission spectroscopy"}
    output = review.inspect("space", [cite, other], context, [finding, other_finding])
    assert output["candidates"][0]["checks"]["instrument"] == "different"
    result = review.challenge(output, [cite, other], [finding, other_finding])["candidates"]
    assert result[0]["exact_span"]
    assert "specialist_context_mismatch" in result[0]["review_needed"]
    assert "possible_shared_evidence_lineage" in result[1]["review_needed"]
    assert all("independent_corroboration_not_established" in r["review_needed"] for r in result)


def test_materials_and_observational_checks_use_candidate_context_only():
    cite, finding = entry("S3", "crossref_abstract", "The survey reports sleep quality.")
    context = {"population_or_material": "college students", "outcome": "sleep quality", "study_design": "survey"}
    checked = review.inspect("medicine_observational", [cite], context, [finding])
    assert checked["candidates"][0]["checks"]["population_or_material"] == "unknown"
    # The critic detects a changed span rather than trusting the specialist.
    mismatch = {**finding, "statement": "not the archived statement"}
    result = review.challenge(checked, [cite], [mismatch])["candidates"][0]
    assert not result["exact_span"]
    assert "primary_fulltext_not_verified" in result["review_needed"]
    cite, finding = entry("S4", "ncbi_oai_fulltext", "The compressive strength of concrete was measured after 28 days.")
    checked = review.inspect("technology_materials", [cite],
                             {"subject": "concrete", "measurement": "flexural test", "timeframe": "28 days"}, [finding])
    assert checked["candidates"][0]["checks"]["measurement"] == "unknown"
    assert checked["candidates"][0]["checks"]["timeframe"] == "reported"


def test_separate_graph_stages_run_after_follow_up_and_lose_stale_attempt():
    evidence = ([], {}, [], {})
    trace = []

    def run(owned, challenge):
        return run_evidence_workflow(lambda: ([], {}), lambda _: [], lambda *_: evidence, lambda e: e,
                                     external=True, owned=owned, record=trace.append,
                                     specialize=lambda _: {"domain": "space"}, challenge=challenge)

    result = run(lambda: True, lambda _, s: {"domain_checked": s["domain"]})
    assert result["provenance_critic"] == {"domain_checked": "space"}
    assert trace[-3:] == ["follow_up", "verify_domain_context", "challenge_domain_provenance"]
    trace.clear()
    active = True

    def lose_lease(*_):
        nonlocal active
        active = False
        return {"stale": True}

    assert run(lambda: active, lose_lease) is None
    assert "challenge_domain_provenance" not in trace
