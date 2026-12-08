"""Software fixtures for the single-lookup and fallback contract."""
import base64
from hashlib import sha256

from ares.collection import EvidenceCollector
from ares.providers import ProviderError
from test_curing_tables import fixture, wanted


def records():
    _, fixtures = fixture()
    text, attrs = fixtures["source"]
    raw = b"software fixture for archive integrity"
    attrs.update(original_sha256=sha256(raw).hexdigest(), original_xml_base64=base64.b64encode(raw).decode(),
                 original_format="oai_pmh_jats", envelope_identity="matched",
                 license="https://creativecommons.org/licenses/by/4.0/", references=[],
                 requested_pmcid="PMC41")
    archive = {"origin": "ncbi_oai_fulltext", "document": attrs, "text": text,
               "study_id": "10.1234/fixture", "license_status": attrs["license"]}
    bioc = {**archive, "origin": "ncbi_bioc_fulltext",
            "document": {"identity_status": "matched", "requested_pmcid": "PMC41", "references": []}}
    return bioc, archive


def runner(fetch, *, stopped=lambda: False, table_time=lambda: True):
    class Provider:
        def table_archive(self, pmcid):
            return fetch(pmcid)
    stored = []
    collector = EvidenceCollector(Provider(), lambda docs: stored.extend(docs) or ["source-id"],
                                  lambda *args: None, stopped, True,
                                  table_request=wanted("81.0"), table_time=table_time)
    return collector, stored


def test_native_archive_replaces_alternate_format_once():
    bioc, xml = records()
    calls = []
    collector, stored = runner(lambda pmcid: calls.append(pmcid) or xml)
    collector.accept_document([], "PMC41", 0, bioc)
    collector.accept_document([], "PMC41", 0, bioc)
    assert calls == ["PMC41"]
    assert stored[0] == xml
    assert collector.resolved_table_source == "source-id"
    assert collector.audit["table_archive"]["status"] == "collected"


def test_timeout_and_identity_mismatch_keep_bioc():
    bioc, xml = records()
    for result, expected in (
        ({**xml, "study_id": "10.1234/unrelated"}, "identity_mismatch"),
        ({**xml, "document": {**xml["document"], "original_sha256": "0" * 64}}, "no_verified_table"),
        ({**xml, "document": {**xml["document"], "tables": []}}, "no_verified_table"),
    ):
        collector, stored = runner(lambda pmcid: result)
        collector.accept_document([], "PMC41", 0, bioc)
        assert stored == [bioc]
        assert collector.audit["table_archive"]["status"] == expected
        assert collector.resolved_table_source is None

    def timeout(_):
        raise ProviderError("timeout", attempts=[{"provider": "NCBI PMC OAI", "reason": "timeout"}])
    collector, stored = runner(timeout)
    collector.accept_document([], "PMC41", 0, bioc)
    assert stored == [bioc]
    assert collector.audit["errors"][0]["attempts"][0]["reason"] == "timeout"


def test_cancellation_and_insufficient_budget_prevent_late_work():
    bioc, xml = records()
    cancelled = False

    def fetch(_):
        nonlocal cancelled
        cancelled = True
        return xml

    collector, stored = runner(fetch, stopped=lambda: cancelled)
    collector.accept_document([], "PMC41", 0, bioc)
    assert not stored
    collector, stored = runner(lambda _: None, table_time=lambda: False)
    collector.accept_document([], "PMC41", 0, bioc)
    assert stored == [bioc] and collector.audit["table_archive"]["status"] == "budget_exhausted"


def test_recovery_reads_only_the_scoped_archive_and_preserves_citation_budget():
    import json
    from ares.curing_tables import recover_passage

    _, xml = records()
    row = {"source_id": "source-id", "text": xml["text"], "metadata": json.dumps(xml["document"])}
    class DB:
        def execute(self, sql, args):
            assert args[:3] == ("owner-project", "source-id", "excluded-upload")
            assert "s.project_id=?" in sql and "s.digest<>?" in sql and "source_reviews" in sql
            return self

        def fetchone(self):
            return row

    passages = [{"source_id": "other-paper"}]
    result = recover_passage(DB(), "owner-project", passages, "source-id", "excluded-upload", wanted("81"), limit=1)
    assert len(result) == 1 and result[0]["source_id"] == "source-id"
    assert result[0]["text"] == row["text"][result[0]["start_offset"]:result[0]["end_offset"]]
    row = None
    assert recover_passage(DB(), "owner-project", passages, "source-id", "excluded-upload", wanted("81")) == passages


def test_no_fiber_lookup_requires_matching_original_with_explicit_missing_cell():
    bioc, xml = records()
    bioc["text"] = "Pervious concrete compressive strength for the control mix PC_FPP_0%."
    calls = []
    collector, stored = runner(lambda pmcid: calls.append(pmcid) or xml)
    collector.table_request = None
    collector.control_table_request = {"age": "90"}
    collector.accept_document([], "PMC41", 0, bioc)
    collector.accept_document([], "PMC41", 0, bioc)
    assert calls == ["PMC41"] and stored[0] == xml
    assert collector.audit["table_archive"]["status"] == "collected"
    collector, stored = runner(lambda _: xml)
    collector.table_request = None
    collector.control_table_request = {"age": "28"}
    collector.accept_document([], "PMC41", 0, bioc)
    assert stored == [bioc]
    assert collector.audit["table_archive"]["status"] == "no_verified_table"
