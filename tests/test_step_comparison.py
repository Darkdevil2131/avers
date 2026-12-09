from ares import step_comparison


CONTEXT = {
    "subject": "iPhone", "measurement": "step count", "study_design": "cross-sectional",
    "population_or_material": "healthy adults", "conditions": "free-living",
}


def test_results_query_is_neutral_and_bound_to_the_actual_protocol():
    question = "iPhone mean daily step count compared with pedometer in the free-living validation study"
    assert step_comparison.scoped(question, CONTEXT)
    output = step_comparison.retrieval_query()
    assert all(word in output for word in ("iPhone", "pedometer", "steps per day"))
    assert not any(word in output.lower() for word in ("significant", "lower", "higher"))
    assert not any(c.isdigit() for c in output)


def test_other_populations_methods_and_qualified_queries_keep_the_original_query_path():
    question = "iPhone mean daily step count compared with pedometer in the free-living validation study"
    for field, value in (("population_or_material", "children"), ("population_or_material", ""),
                         ("study_design", "randomized"), ("conditions", "treadmill"),
                         ("measurement", "distance"), ("subject", "fitness band")):
        assert not step_comparison.scoped(question, dict(CONTEXT, **{field: value}))
    assert not step_comparison.scoped(question + " for adults older than 65", CONTEXT)
    assert not step_comparison.scoped(question + " in winter", CONTEXT)
    assert not step_comparison.scoped(question.replace("pedometer", "accelerometer"), CONTEXT)


def test_verbatim_draft_can_supply_protocol_in_fingerprint_but_not_remove_qualifiers():
    statements = (
        "The iPhone measured a higher mean daily step count than the pedometer.",
        "The mean daily step count was higher with the iPhone than with the pedometer.",
        "The mean step count measured using the iPhone was lower than that measured using the pedometer.",
    )
    for statement in statements:
        assert step_comparison.scoped_draft_statement(statement, statement, CONTEXT)
        assert not step_comparison.scoped_draft_statement(statement, statement + " In children.", CONTEXT)
    for statement in (
        statements[0].replace("The iPhone", "Among older adults the iPhone"),
        statements[0].replace("higher", "not higher"),
        statements[0].replace("higher", "significantly higher"),
        statements[0].replace("daily", "weekly"),
        statements[0].replace("iPhone", "iPhone 14"),
        statements[0].replace("higher", "+higher"),
    ):
        assert not step_comparison.scoped_draft_statement(statement, statement, CONTEXT)
    for context in (dict(CONTEXT, conditions="treadmill"), dict(CONTEXT, population_or_material="children"),
                    dict(CONTEXT, timeframe="after 6 weeks"), dict(CONTEXT, units="steps/minute")):
        assert not step_comparison.scoped_draft_statement(statements[0], statements[0], context)


def test_explicit_child_comparison_blocks_automated_direction_without_a_prediction(monkeypatch):
    from ares import claim_review

    claim = "The iPhone measured a higher mean daily step count than the pedometer."
    assert not step_comparison.needs_population_review(claim, CONTEXT)
    assert step_comparison.needs_population_review("In children, " + claim, CONTEXT)
    pediatric = dict(CONTEXT, population_or_material="school-age children")
    assert step_comparison.needs_population_review(claim, pediatric)
    assert not step_comparison.needs_population_review("A different pediatric observation.", pediatric)

    def fail_if_called():
        raise AssertionError("Blocked comparison must not load a direction model")

    monkeypatch.setattr(claim_review, "load", fail_if_called)
    report = claim_review.screen([{"label": "S1"}], claim, population_review_required=True)
    assert report["status"] == "population_review_required"
    assert report["attempted"] == 0 and report["items"] == []
