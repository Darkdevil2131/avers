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
