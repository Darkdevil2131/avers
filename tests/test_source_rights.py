"""Provider/rights controls. Synthetic XML tests mechanics, not scientific accuracy."""
import io
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest

from ares.documents import ConflictingLicense, parse_jats, parse_pmc_record
from ares.providers import ProviderError
from ares.source_rights import POLICY_VERSION, ROUTES
from ares.source_trace import source_trace
from test_research import client, project, run


LICENSE = "https://creativecommons.org/licenses/by/4.0/"
RESTRICTIVE = "https://creativecommons.org/licenses/by-nc/4.0/"
ARTICLE = """<article xmlns:xlink="http://www.w3.org/1999/xlink">
<front><article-meta><article-id pub-id-type="pmcid">PMC123</article-id>
<title-group><article-title>Humidity coating stability</article-title></title-group>
<permissions>{licences}</permissions></article-meta></front>
<body><sec><title>Results</title><p>At high humidity the coating lost stability.</p></sec></body>
</article>"""


def article(licences=None):
    licence = licences if licences is not None else f'<license xlink:href="{LICENSE}"/>'
    return ARTICLE.format(licences=licence).encode()


def test_fixed_approved_routes_do_not_interpret_query_as_route():
    query = "coating & format=xml + humidity"
    parsed = urlsplit(ROUTES["europe_search"].url({"query": query, "format": "json"}))
    assert (parsed.scheme, parsed.netloc, parsed.path) == (
        "https", "www.ebi.ac.uk", "/europepmc/webservices/rest/search"
    )
    assert parse_qs(parsed.query) == {"query": [query], "format": ["json"]}
    assert ROUTES["ncbi_bioc"].url(pmcid="PMC123").endswith("/PMC123/unicode")
    with pytest.raises(ValueError):
        ROUTES["ncbi_bioc"].url(pmcid="123")
    with pytest.raises(ValueError):
        ROUTES["europe_search"].url(pmcid="PMC123")


@pytest.mark.parametrize("licences", [
    f'<license xlink:href="{RESTRICTIVE}"><license-p><ext-link xlink:href="{LICENSE}"/></license-p></license>',
    f'<license xlink:href="{LICENSE}"/><license href="{RESTRICTIVE}"/>',
    f'<license xlink:href="{LICENSE}"/><license href="https://creativecommons.org/licenses/by-sa/4.0/"/>',
])
def test_explicit_conflict_cannot_be_overridden_by_an_open_link(licences):
    with pytest.raises(ConflictingLicense):
        parse_jats(article(licences), "PMC123")


def test_archive_datestamp_is_not_publication_status():
    envelope = (b'<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record>'
                b'<header><identifier>oai:pubmedcentral.nih.gov:123</identifier><datestamp>2025-04-06</datestamp></header>'
                b'<metadata>' + article() + b'</metadata></record></GetRecord></OAI-PMH>')
    result = parse_pmc_record(envelope, "PMC123")
    rights = result["document"]["source_rights"]
    assert rights["version"] == "2025-04-06" and rights["version_basis"] == "archive_datestamp"
    assert rights["publication_status"] == "not_checked"
    trace = source_trace(result["origin"], result["license_status"], result["document"])
    assert trace["original_verified"] and trace["source_rights"] == rights
    assert "source_rights" not in source_trace(result["origin"], result["license_status"],
                                              {**result["document"], "original_sha256": "0" * 64})


@pytest.mark.parametrize("available", [False, True])
def test_rights_receipt_reaches_authenticated_run_without_changing_assessment(tmp_path, available):
    from ares.providers import EuropePMC

    calls = []

    class FixtureTransport:
        def open(self, request, timeout):
            endpoint = urlsplit(request.full_url)
            calls.append(endpoint.path)
            if endpoint.path.endswith("/search"):
                return io.BytesIO(json.dumps({"resultList": {"result": [
                    {"id": "123", "source": "PMC", "title": "Humidity coating stability",
                     "pmcid": "PMC123", "isOpenAccess": "Y", "abstractText": "UNAUTHORISED ABSTRACT"}
                ]}}).encode())
            assert re.fullmatch(r"/europepmc/webservices/rest/PMC123/fullTextXML", endpoint.path)
            if available:
                return io.BytesIO(article())
            return io.BytesIO(article(
                f'<license href="{RESTRICTIVE}"><license-p><ext-link href="{LICENSE}"/></license-p></license>'
            ))

    provider = EuropePMC()
    provider.opener = FixtureTransport()
    api = client(tmp_path, provider=provider)
    pid = project(api)
    rid = run(api, pid, external=True)
    report = api.get(f"/projects/{pid}/runs/{rid}/report").raise_for_status().json()
    assert report["assessment"] == "inconclusive"
    assert "UNAUTHORISED ABSTRACT" not in json.dumps(report)
    if available:
        assert report["collection"]["fulltext_stored"] == 1
        evidence = next(c for c in report["citations"] if c["origin"] == "europepmc_fulltext")
        trace = evidence["source_trace"]
        assert trace["original_verified"] and trace["archive_sha256"]
        assert trace["source_rights"]["policy"] == POLICY_VERSION
        assert trace["source_rights"]["content"] == "licensed_original"
        assert trace["source_rights"]["licence"] == LICENSE
    else:
        assert report["collection"]["fulltext_stored"] == 0
        assert all("fullTextXML" in p or p.endswith("/search") for p in calls)
        failure = next(e for e in report["collection"]["errors"] if e["stage"] == "fulltext")
        assert failure["attempts"] == [{"provider": "Europe PMC", "reason": "unsupported_license"}]
        assert not any(c["source_trace"]["original_verified"] for c in report["citations"])
        catalogue = next(c for c in report["citations"] if c["origin"] == "europepmc_metadata")
        assert catalogue["source_trace"]["source_rights"]["content"] == "metadata_only"
        assert catalogue["source_trace"]["source_rights"]["licence"] is None
