"""Software fixtures for outcome and method pairing, not scientific evidence."""
import json

from ares import measurement_audit as audit


def cell(value, header=False):
    return {"text": value, "header": header, "text_truncated": False, "rowspan": "1", "colspan": "1"}


TABLE = {
    "id": "test-table", "label": "Table 2",
    "rows": [[cell(x, True) for x in ("SampleNo.", "Feed Speed (mm/s)", "TensileStrength (MPa)", "Flexural Strength (MPa)")],
             [cell(x) for x in ("A2", "20", "13 ± 2", "35 ± 3")],
             [cell(x) for x in ("B2", "40", "42 ± 1", "70 ± 1")]],
}
METHOD = (
    "Tensile and flexural specimens were conditioned at 20 °C and 50% relative humidity according to the "
    "ASTM D 001-2000 standard and the ASTM D002-2000 standard at a crosshead speed of 2 mm/min and 5 mm/min, respectively."
)
RESULT = "The tensile strength and flexural strength of the sample (sample No. A2) were 13 MPa and 35 MPa respectively"
FINGERPRINT = {
    "subject": "Fiber laminate", "population_or_material": "Fiber laminate, sample A2",
    "timeframe": "specimens conditioned at 20 °C and 50% relative humidity",
    "outcome": "tensile strength", "units": "MPa", "conditions": "20 mm/s feed speed",
    "measurement": "ASTM D 001-2000 tensile testing, 2 mm/min",
}
CORRECT = "The fiber laminate showed a tensile strength of 13 MPa."
SWAP = "The fiber laminate showed a tensile strength of 35 MPa."
EXTENDED = "The fiber laminate showed a tensile strength of 35 MPa after 20 days of outdoor exposure."
SOURCE = {"source_id": "s1", "study_id": "10.5555/fixture", "origin": "europepmc_fulltext",
          "title": "Fiber laminate software fixture", "start_offset": 0, "end_offset": len(METHOD), "text": METHOD}


class Archive:
    def __init__(self, text, table):
        self.record = text, json.dumps({"identity_status": "matched", "tables": [table]})

    def execute(self, query, parameters):
        assert parameters == ("p", "s1")
        return self

    def fetchone(self):
        return self.record


def test_exact_constrained_row_can_flag_swap_without_assigning_support():
    recovered, = audit.recover(Archive(METHOD + "\n\n" + RESULT, TABLE), "p", [SOURCE],
                               audit.request(CORRECT, FINGERPRINT))
    assert recovered["text"] == RESULT
    citation = {**recovered, "label": "S1", "quote": recovered["text"]}
    assert audit.rank_findings([citation], [])[0]["statement"] == RESULT
    check = audit.outcome_check(audit.request(CORRECT, FINGERPRINT), [citation])
    assert check["code"] == "verify_measurement_row"
    check = audit.outcome_check(audit.request(SWAP, FINGERPRINT), [citation])
    assert check["code"] == "verify_reported_outcome"
    assert "13 ± 2 MPa for tensile strength" in check["observed"]


def test_rejects_other_specimen_conditions_test_speed_and_unmatched_exposure():
    db = Archive(METHOD + "\n\n" + RESULT, TABLE)
    for change in ({"population_or_material": "Fiber laminate, sample B2"},
                   {"conditions": "21 mm/s feed speed"},
                   {"measurement": "ASTM D 001-2000 tensile testing, 5 mm/min"}):
        wanted = audit.request(CORRECT, {**FINGERPRINT, **change})
        assert audit.recover(db, "p", [SOURCE], wanted) == [SOURCE]
    swapped = Archive(METHOD + "\n\n" + RESULT.replace("13 MPa and 35 MPa", "35 MPa and 13 MPa"), TABLE)
    assert audit.recover(swapped, "p", [SOURCE], audit.request(CORRECT, FINGERPRINT)) == [SOURCE]
    assert audit.request(EXTENDED, FINGERPRINT) is None
    gap = audit.unmatched_condition(EXTENDED, {**FINGERPRINT, "timeframe": "after 20 days of outdoor exposure"})
    assert gap["code"] == "unmatched_measurement_condition" and gap["citations"] == []


def test_archive_lookup_requires_one_discovered_subject_matching_doi():
    wanted = audit.request(CORRECT, FINGERPRINT)
    records = [{"title": "Fiber laminate fabrication", "origin": "crossref_abstract", "study_id": "10.5555/one"},
               {"title": "Other material fabrication", "origin": "crossref_abstract", "study_id": "10.5555/two"}]
    assert audit.preferred_abstract(records, "Fiber laminate tensile flexural results", wanted) == "10.5555/one"
    assert audit.preferred_abstract(records, "Composite tensile flexural results", wanted) is None
    records[1]["title"] = "Fiber laminate testing"
    assert audit.preferred_abstract(records, "Fiber laminate tensile flexural results", wanted) is None


def test_resolved_archive_keeps_its_row_within_the_existing_passage_budget():
    class FollowUpArchive(Archive):
        def execute(self, query, parameters):
            assert parameters == ("p", "s1") and "s.project_id=?" in query
            self.fetch_result = (SOURCE if "review_version" in query else self.record)
            return self

        def fetchone(self):
            return self.fetch_result

    db = FollowUpArchive(METHOD + "\n\n" + RESULT, TABLE)
    abstract = {**SOURCE, "source_id": "s2", "origin": "crossref_abstract"}
    wanted = audit.request(SWAP, FINGERPRINT)
    assert audit.recover(db, "p", [abstract], wanted) == [abstract]
    only, = audit.recover(db, "p", [abstract], wanted, resolved_source="s1", limit=1)
    assert only["source_id"] == "s1" and only["text"] == RESULT
