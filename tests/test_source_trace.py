"""Software fixtures for archive and linking safeguards, not scientific evidence."""

import base64
from hashlib import sha256

import pytest

from ares.collection import EvidenceCollector
from ares.source_trace import source_trace
from test_evidence import CONTEXT
from test_research import client, project


def test_open_archive_trace_requires_identity_license_and_matching_original():
    original = b"software fixture, not a research archive"
    license_url = "https://creativecommons.org/licenses/by/4.0/"
    document = {"original_sha256": sha256(original).hexdigest(), "license": license_url,
                "original_xml_base64": base64.b64encode(original).decode(),
                "identity_status": "matched"}
    for flags in ({"identity_status": "not_reported"}, {"original_sha256": "0"*64},
                  {"original_xml_base64": "invalid"}, {"license": "unverified"}):
        assert source_trace("europepmc_fulltext", license_url, {**document, **flags})["status"] == "original_unverified"
    verified = source_trace("europepmc_fulltext", license_url, document)
    assert verified["status"] == "open_archive" and verified["original_verified"]
    assert verified["archive_sha256"] == sha256(original).hexdigest()


@pytest.mark.parametrize("origin,exclusion,status", [
    ("crossref_abstract", "abstract-only", "abstract_only"),
    ("europepmc_metadata", "metadata-only", "catalogue_record"),
    ("europepmc_fulltext", "original-unverified", "original_unverified"),
])
def test_only_discovery_material_cannot_supply_a_directional_verdict(tmp_path, origin, exclusion, status):
    api = client(tmp_path)
    pid = project(api)
    prefix = f"/projects/{pid}"
    claim = api.post(prefix + "/claims", json={"statement": "Moisture affects the test coating.",
                                               "fingerprint": CONTEXT}).raise_for_status().json()["id"]
    text = "The test coating changed after exposure to moisture."
    storage = api.app.state.storage
    with storage.connect() as db:
        source = storage.add_source(db, pid, {"text": text, "url": "https://example.invalid/manuscript",
                                             "title": "Software fixture", "study_id": "10.2222/artificial",
                                             "license_status": "Fixture", "origin": origin}, "fixture")
    api.post(prefix + f"/claims/{claim}/evidence", json={
        "source_id": source["id"], "start_offset": 0, "end_offset": len(text), "stance": "supports",
        "fingerprint": CONTEXT, "rationale": "Explicit software fixture evidence link.",
    }).raise_for_status()
    result = api.post(prefix + "/runs", json={"question": "Moisture test coating", "claim_id": claim})
    result.raise_for_status()
    report = api.get(prefix + f'/runs/{result.json()["id"]}/report').raise_for_status().json()
    assert report["assessment"] == "inconclusive"
    evidence, = report["reviewed_claim"]["evidence"]
    assert exclusion in evidence["exclusions"]
    assert evidence["source_trace"]["status"] == status


def test_spider_rechecks_only_one_discovered_doi_at_a_time():
    class Provider:
        def fulltext_from_archive(self, _):
            raise AssertionError("Selection must not fetch anything.")
    collector = EvidenceCollector(Provider(), lambda _: [], lambda *_: None, lambda: False, True)
    one = {"label": "S1", "origin": "crossref_abstract", "study_id": "10.2222/one"}
    two = {"label": "S2", "origin": "crossref_abstract", "study_id": "10.2222/two"}
    assert collector.cited_abstract_doi([one], [{"citation": "S1"}]) is None
    collector.records.extend([one, two])
    assert collector.cited_abstract_doi([one], [{"citation": "S1"}]) == "10.2222/one"
    assert collector.cited_abstract_doi([one, two], [{"citation": "S1"}, {"citation": "S2"}]) is None
    native = {"label": "S3", "source_trace": {"status": "open_archive"}}
    assert collector.cited_abstract_doi([one, native], [{"citation": "S1"}, {"citation": "S3"}]) is None
    collector.seen.update(["PMC1", "PMC2", "PMC3", "PMC4"])
    assert collector.cited_abstract_doi([one], [{"citation": "S1"}]) is None


def test_pmc_alias_is_only_returned_for_an_identity_checked_intact_archive():
    raw = b"""<article><front><article-meta>
      <article-id pub-id-type="pmcid">PMC12345</article-id>
      <permissions><license href="https://creativecommons.org/licenses/by/4.0/"/></permissions>
      </article-meta></front><body><p>Software fixture.</p></body></article>"""
    from ares.documents import parse_jats
    record = parse_jats(raw,'PMC12345')
    doc = record['document']
    assert source_trace(record['origin'], record['license_status'], doc)['archive_pmcid'] == 'PMC12345'
    damaged = {**doc, 'original_sha256': '1'*64}
    assert 'archive_pmcid' not in source_trace(record['origin'],record['license_status'],damaged)
    assert 'archive_pmcid' not in source_trace('user_supplied',record['license_status'],doc)
