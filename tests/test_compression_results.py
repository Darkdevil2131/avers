"""Synthetic tests of exact passage selection and archive-only scope."""
from ares import compression_results as results
from ares.retrieval import _backfill_compression_result

QUESTION = "What compressive strength after 28 days is reported at 25% PET replacement of coarse aggregate?"
MATCH = "At 25% PET replacement, compressive strength was 8 MPa after 7 days and 9 MPa after 28 days."
WRONG = "At 5% PET replacement, compressive strength was 20 MPa after 28 days."
TEXT = WRONG + "\n\n" + MATCH
PAPER = {"source_id": "a", "origin": "ncbi_oai_fulltext", "title": "Coarse aggregate replacement software fixture",
         "digest": "abc", "text": WRONG, "start_offset": 0, "end_offset": len(WRONG)}


class Archive:
    def execute(self, query, parameters):
        assert parameters == ("a",)
        return self

    def fetchone(self):
        return (TEXT,)


def test_scope_checks_requested_dose_and_age_in_one_complete_measurement():
    assert results.scope(QUESTION) == ("25", "28")
    for ambiguous in (QUESTION.replace("25%", "5% or 25%"), QUESTION.replace("after 28 days", "after curing"),
                      QUESTION.replace("coarse", "fine"), QUESTION.replace("compressive", "flexural")):
        assert results.scope(ambiguous) is None
    for wrong in (WRONG, MATCH.replace("28 days", "90 days"), MATCH.replace("MPa after 28", "kPa after 28"),
                  MATCH.replace("was", "was predicted to be")):
        assert results.matching_span(wrong, ("25", "28")) is None
    assert results.matching_span(TEXT, ("25", "28")) == (len(WRONG) + 2, len(TEXT))


def test_backfill_keeps_source_budget_and_ranking_requires_eligible_exact_span():
    other = {**PAPER, "source_id": "b", "origin": "user_pdf"}
    passages, audit = _backfill_compression_result(Archive(), [PAPER, other], QUESTION, 2)
    first, second = passages
    assert audit["compression_result_backfill"] == results.POLICY
    assert first["source_id"] == PAPER["source_id"] and first["text"] == MATCH and second == other
    citations = [{**first, "label": "S1", "quote": MATCH}]
    finding, = results.rank_findings(citations, QUESTION, [])
    assert finding["statement"] == MATCH and finding["method"] == results.POLICY
    assert finding["start_offset"] == len(WRONG) + 2
    assert results.rank_findings([{**citations[0], "origin": "crossref_abstract"}], QUESTION, []) == []
    assert _backfill_compression_result(None, [other], QUESTION, 2) == ([other], {})
