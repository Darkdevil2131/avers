"""Synthetic tests of exact passage selection and archive-only scope."""
from io import BytesIO
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from ares import compression_results as results
from ares.collection import EvidenceCollector, draft_counterevidence
from ares.documents import UnsupportedLicense
from ares.providers import EuropePMC, ProviderError
from ares.retrieval import _backfill_compression_result

QUESTION = "What compressive strength after 28 days is reported at 25% PET replacement of coarse aggregate?"
MATCH = "At 25% PET replacement, compressive strength was 8 MPa after 7 days and 9 MPa after 28 days."
WRONG = "At 5% PET replacement, compressive strength was 20 MPa after 28 days."
TEXT = WRONG + "\n\n" + MATCH
PAPER = {"source_id": "a", "origin": "ncbi_oai_fulltext", "title": "Coarse aggregate replacement software fixture",
         "digest": "abc", "text": WRONG, "start_offset": 0, "end_offset": len(WRONG)}
CONCRETE_QUESTION = QUESTION.removesuffix("?") + " in concrete?"
DOI = "10.5555/software-fixture"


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


@pytest.mark.parametrize(("record", "expected"), [
    ({"doi": DOI.upper(), "pmcid": "PMC123"}, "PMC123"),
    ({"doi": "10.5555/wrong", "pmcid": "PMC123"}, None),
    ({"errmsg": "not mapped"}, None),
])
def test_identifier_converter_requires_exact_returned_identity(record, expected):
    class Opener:
        def open(self, request, timeout):
            target = urlsplit(request.full_url)
            assert target.netloc == "pmc.ncbi.nlm.nih.gov" and timeout == 8
            assert parse_qs(target.query)["ids"] == [DOI]
            return BytesIO(json.dumps({"status": "ok", "records": [record]}).encode())

    provider = EuropePMC()
    provider.opener = Opener()
    assert provider.resolve_pmcid(DOI) == expected


def test_archive_first_retrieval_respects_authoritative_license_failure(monkeypatch):
    provider = EuropePMC()
    archive = {"study_id": DOI, "document": {}}
    monkeypatch.setattr(provider, "pmc_record", lambda pmcid: archive)
    monkeypatch.setattr(provider.opener, "open", lambda *args, **kwargs: pytest.fail("Unexpected fallback"))
    assert provider.fulltext_from_archive("PMC123") is archive

    def refuse(pmcid):
        raise UnsupportedLicense("Software fixture")

    monkeypatch.setattr(provider, "pmc_record", refuse)
    with pytest.raises(ProviderError) as error:
        provider.fulltext_from_archive("PMC123")
    assert error.value.attempts == [{"provider": "NCBI PMC OAI", "reason": "unsupported_license"}]


@pytest.mark.parametrize("archive_doi", [DOI, "10.5555/wrong", None])
def test_discovered_identifier_uses_one_existing_slot_and_checks_archive_doi(archive_doi):
    fetched = []
    stored = []
    events = []

    class Provider:
        def resolve_pmcid(self, doi):
            assert doi == DOI
            return "PMC1"

        def fulltext(self, pmcid):
            fetched.append(pmcid)
            return {"study_id": archive_doi, "text": MATCH, "license_status": "fixture",
                    "document": {"references": []}, "origin": "ncbi_oai_fulltext", "pmcid": pmcid}

    def store(records):
        stored.extend(records)
        return [str(n) for n, _ in enumerate(records)]

    records = [{"pmcid": f"PMC{n}", "is_open_access": True, "url": f"https://example.org/{n}"}
               for n in range(2, 5)]
    abstracts = [{"study_id": "10.5555/fine", "origin": "crossref_abstract",
                  "title": "PET fine aggregate concrete", "text": MATCH},
                 {"study_id": DOI, "origin": "crossref_abstract",
                  "title": "PET coarse aggregate concrete", "text": MATCH}]
    doi = results.preferred_abstract(abstracts, CONCRETE_QUESTION)
    assert doi == DOI and results.preferred_abstract(abstracts, QUESTION) is None
    collector = EvidenceCollector(Provider(), store, lambda stage, payload: events.append(stage),
                                  lambda: False, True)
    collector.collect("primary_evidence", CONCRETE_QUESTION, "Fixture", 2,
                      discovery=lambda: (records, {}), preferred_doi=doi, retain_next_root=True)
    assert fetched == ["PMC1", "PMC2"] and collector.references == [("PMC3", 0)]
    assert collector.audit["archive_resolution"]["pmcid"] == "PMC1"
    assert any(item.get("pmcid") == "PMC1" for item in stored) is (archive_doi == DOI)
    assert "archive_resolution_completed" in events
    _, contrary_query, _ = draft_counterevidence(CONCRETE_QUESTION)
    assert all(term in contrary_query for term in ('"PET"', '"coarse aggregate"', '"compressive strength"', 'concrete'))


def test_dose_trend_backfill_is_exact_and_cannot_answer_a_timed_claim():
    # Synthetic fixture, not an assertion about actual concrete.
    question = ("Shredded PET coarse aggregate replacement effect on "
                "compressive strength of unreinforced concrete.")
    statement = ("The compressive strength results showed an increase in strength "
                 "as the percentage of PET replacement increased.")
    timed = question + " After 90 days of curing."
    source = {**PAPER, "title": "Shredded PET coarse aggregate replacement in concrete"}

    class TrendArchive(Archive):
        def fetchone(self):
            return (WRONG + "\n\n" + statement,)

    assert results.trend_scope(question)
    for unfit in (timed, question + " At ninety days.", question.replace("coarse", "fine"),
                  question.replace("Shredded", "Pelletized"), question + " At 25% replacement.",
                  question + " Does the weaker result remain?"):
        assert not results.trend_scope(unfit)
    assert not results.matching_trend_span(statement.replace("showed", "are expected to show"))
    unrelated = {**source, "source_id": "b", "title": "PET concrete made with fine aggregate"}
    candidates, audit = _backfill_compression_result(TrendArchive(), [source, unrelated], question, 2)
    first, second = candidates
    assert second == unrelated and len(candidates) == 2
    assert first["text"] == statement and first["start_offset"] == len(WRONG) + 2
    assert audit == {"compression_result_backfill": results.TREND_POLICY}
    assert _backfill_compression_result(None, [source, unrelated], timed, 2) == ([source, unrelated], {})
    citation = {**first, "label": "S1", "quote": statement}
    finding, = results.rank_trend_findings([citation], question, [])
    assert finding["statement"] == statement and finding["status"] == "candidate"
    assert finding["method"] == results.TREND_POLICY
    assert results.rank_trend_findings([citation], timed, []) == []
    assert results.rank_trend_findings([{**citation, "origin": "crossref_abstract"}], question, []) == []
