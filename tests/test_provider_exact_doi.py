"""Software-only tests of an exact DOI fallback and collection provenance."""
from io import BytesIO
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from ares.collection import EvidenceCollector
from ares.providers import EuropePMC, ProviderError

DOI = "10.5555/software-fixture"


@pytest.mark.parametrize(("records", "hits", "expected"), [
    ([{"doi": DOI.upper(), "pmcid": "PMC123", "isOpenAccess": "Y"}], 1, "PMC123"),
    ([{"doi": "10.5555/wrong", "pmcid": "PMC123", "isOpenAccess": "Y"}], 1, None),
    ([{"doi": DOI, "pmcid": "PMC123", "isOpenAccess": "N"}], 1, None),
    ([{"doi": DOI, "pmcid": "PMC123", "isOpenAccess": "Y"},
      {"doi": DOI, "pmcid": "PMC124", "isOpenAccess": "Y"}], 2, None),
    ([{"doi": DOI, "pmcid": "PMC123", "isOpenAccess": "Y"}], 4, "unavailable"),
])
def test_transient_mapping_failure_uses_at_most_one_bounded_exact_open_doi_query(records, hits, expected):
    provider = EuropePMC()
    requests = []

    def open_request(request, timeout):
        url = urlsplit(request.full_url)
        requests.append(url.netloc)
        query = parse_qs(url.query)
        if url.netloc == "pmc.ncbi.nlm.nih.gov":
            assert query["ids"] == [DOI] and timeout == 8
            raise TimeoutError("private upstream timeout")
        assert url.netloc == "www.ebi.ac.uk" and timeout == 12
        assert query["query"] == [f'DOI:"{DOI}"'] and query["pageSize"] == ["3"]
        return BytesIO(json.dumps({"hitCount": hits, "resultList": {"result": records}}).encode())

    provider.opener.open = open_request
    if expected == "unavailable":
        with pytest.raises(ProviderError) as error:
            provider.resolve_pmcid_with_provenance(DOI, stopped=lambda: False)
        assert error.value.attempts[-1] == {
            "provider": "Europe PMC DOI index", "reason": "invalid_or_unreadable_content"}
    else:
        pmcid, provenance = provider.resolve_pmcid_with_provenance(DOI, stopped=lambda: False)
        assert pmcid == expected
        assert provenance == {"provider": "Europe PMC DOI index", "attempts": [
            {"provider": "NCBI PMC ID Converter", "reason": "timeout"},
            {"provider": "Europe PMC DOI index", "reason": "mapped" if expected else "not_mapped"},
        ]}
    assert requests == ["pmc.ncbi.nlm.nih.gov", "www.ebi.ac.uk"]


def test_catalogue_no_mapping_and_cooldown_do_not_launch_a_second_lookup(monkeypatch):
    import urllib.error

    for outcome in ("not_mapped", "rate_limited", "retry_after", "stopped", "unsafe_suffix"):
        provider = EuropePMC()
        seen = []

        def open_request(request, timeout):
            url = urlsplit(request.full_url)
            seen.append(url.netloc)
            assert url.netloc == "pmc.ncbi.nlm.nih.gov"
            if outcome == "not_mapped":
                return BytesIO(b'{"status":"ok","records":[]}')
            if outcome in {"rate_limited", "retry_after"}:
                code = 429 if outcome == "rate_limited" else 503
                raise urllib.error.HTTPError(request.full_url, code, "", {"Retry-After": "90"}, None)
            raise TimeoutError()

        monkeypatch.setattr(provider.opener, "open", open_request)
        doi = DOI + '"OR' if outcome == "unsafe_suffix" else DOI
        if outcome == "not_mapped":
            assert provider.resolve_pmcid_with_provenance(doi, stopped=lambda: False) == (
                None, {"provider": "NCBI PMC ID Converter"})
        else:
            with pytest.raises(ProviderError):
                provider.resolve_pmcid_with_provenance(doi, stopped=lambda: outcome == "stopped")
        assert seen == ["pmc.ncbi.nlm.nih.gov"]


def test_mapped_fallback_preserves_collection_provenance_and_one_document_slot():
    accepted, fetched = [], []

    class Provider:
        def resolve_pmcid_with_provenance(self, doi, *, stopped):
            assert doi == DOI and not stopped()
            return "PMC1", {"provider": "Europe PMC DOI index", "attempts": [
                {"provider": "NCBI PMC ID Converter", "reason": "timeout"},
                {"provider": "Europe PMC DOI index", "reason": "mapped"},
            ]}

        def fulltext_from_archive(self, pmcid):
            fetched.append(pmcid)
            return {"study_id": DOI, "text": "Real data never enters this software fixture.",
                    "license_status": "fixture", "document": {"references": []}}

        def fulltext(self, _pmcid):
            raise AssertionError("The other document slot is not available in this test")

    def store(records):
        accepted.extend(records)
        return [str(i) for i in range(len(records))]

    collector = EvidenceCollector(Provider(), store, lambda *_: None, lambda: False, True)
    collector.collect("primary_evidence", "approved query", "Fixture", 1,
                      discovery=lambda: ([{"pmcid": "PMC2", "is_open_access": True,
                                           "url": "https://example.invalid/software-fixture"}], {}),
                      preferred_doi=DOI)
    assert fetched == ["PMC1"]
    assert collector.audit["fulltext_attempted"] == 1 and collector.audit["fulltext_stored"] == 1
    assert collector.audit["archive_resolution"] == {
        "doi": DOI, "provider": "Europe PMC DOI index", "status": "mapped", "pmcid": "PMC1",
        "attempts": [{"provider": "NCBI PMC ID Converter", "reason": "timeout"},
                     {"provider": "Europe PMC DOI index", "reason": "mapped"}],
    }
    assert accepted[-1]["study_id"] == DOI
