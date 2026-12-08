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
