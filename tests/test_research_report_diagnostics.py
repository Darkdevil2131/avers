import pytest

from scripts.research_report_diagnostics import diagnose_evidence

# Isolated software fixture. Repeating the identical text at another source
# offset must not match the annotation on the second occurrence.
SENTENCE = "The exact rationale belongs to this annotated position."
CORPUS = {"gold": {"abstract": [SENTENCE, SENTENCE]}, "other": {"abstract": [SENTENCE]}}
CLAIM = {"evidence": {"gold": [{"sentences": [1]}]}}
SECOND = len(SENTENCE) + 1


def report(document, start, end, findings=()):
    source = " ".join(CORPUS[document]["abstract"])
    citation = {"study_id": document, "label": "S1", "source_id": document,
                "start_offset": start, "end_offset": end, "quote": source[start:end]}
    return {"citations": [citation], "findings": [
        {"citation": "S1", "source_id": document, "start_offset": lo, "end_offset": hi,
         "statement": source[lo:hi]}
        for lo, hi in findings
    ]}


def test_evidence_stage_requires_correct_document_and_original_position():
    full = SECOND + len(SENTENCE)
    cases = [
        (report("other", 0, len(SENTENCE), [(0, len(SENTENCE))]), "source_miss"),
        (report("gold", 0, len(SENTENCE), [(0, len(SENTENCE))]), "passage_miss"),
        (report("gold", 0, full, [(SECOND, SECOND + 12)]), "selector_miss"),
        (report("gold", 0, full, [(SECOND, full)]), "first_match"),
        (report("gold", 0, full, [(0, len(SENTENCE)), (SECOND, full)]), "later_match"),
    ]
    for data, stage in cases:
        assert diagnose_evidence(CLAIM, CORPUS, data)["stage"] == stage
    assert diagnose_evidence({}, CORPUS, cases[-1][0])["stage"] == "unannotated"


def test_corrupt_span_raises_instead_of_becoming_a_retrieval_miss():
    full = SECOND + len(SENTENCE)
    data = report("gold", 0, full, [(SECOND, full)])
    data["findings"][0]["statement"] = "A different sentence."
    with pytest.raises(ValueError, match="Finding text"):
        diagnose_evidence(CLAIM, CORPUS, data)


def test_paired_selector_counts_keeps_benefits_and_regressions_separate():
    from scripts.research_report_diagnostics import paired_selector_counts

    gain = paired_selector_counts([False, True], [True])
    assert gain == {"first_matches": True, "first_gains": True, "first_regressions": False,
                    "any_matches": True, "any_gains": False, "any_regressions": False}
    loss = paired_selector_counts([True], [])
    assert loss["first_regressions"] and loss["any_regressions"]
    assert not loss["first_matches"] and not loss["any_matches"]


def test_shadow_slot_preserves_first_rank_deduplicates_and_stays_bounded():
    from scripts.research_report_diagnostics import reserve_shadow_slot

    def finding(n):
        return {"source_id": "same-paper", "start_offset": n, "end_offset": n + 5}

    primary = [finding(1), finding(2), finding(3)]
    assert reserve_shadow_slot(primary, [finding(1)]) == primary
    assert reserve_shadow_slot(primary, [finding(4), finding(5)]) == [finding(1), finding(4), finding(2)]
    assert reserve_shadow_slot([], [finding(4)]) == [finding(4)]
