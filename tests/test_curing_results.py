"""Software-only boundary tests; the external replay checks real primary evidence."""
from ares.curing_results import annotate as _annotate, outcome_check, request

MATERIAL = "latex modified lightweight cement concrete"
FIBER = "recycled polyester"
PREFIX = f"Repair concrete with 1.20 kg/m3 of {FIBER} fibers had a "
BASE = {
    "units": "MPa",
    "outcome": "compressive strength",
    "timeframe": "14 days",
    "conditions": f"1.20 kg/m3 {FIBER} fibers in {MATERIAL}",
}
FORM = f"Tests used {MATERIAL}. "
COMP = f"In the mixture with 1.20 kg/m3 of {FIBER} fibers, the compressive strength was 20.5 MPa at 6 h and 39.4 MPa at 14 curing days."
FLEX = "The flexural strength was 4.0 MPa at 6 curing hours and 8.1 MPa at 14 days."
WRONG = PREFIX + "compressive strength of 8.1 MPa at 14 days."


def annotate(citations, wanted):
    return _annotate(citations, wanted, {c["source_id"]: "     " + c["quote"] for c in citations})


def cite(text, **overrides):
    return {"origin": "ncbi_oai_fulltext", "quote": text, "text": text, "source_id": "a",
            "label": "S1", "start_offset": 5, "end_offset": 5+len(text), **overrides}


def test_swapped_measurement_preserves_same_archive_and_exact_offsets():
    wanted = request(WRONG, BASE)
    evidence = cite(FORM + COMP + " " + FLEX)
    marked = annotate([evidence], wanted)[0]
    assert marked["quote"] == COMP + " " + FLEX
    assert evidence["quote"][marked["start_offset"]-5:marked["end_offset"]-5] == marked["quote"]
    assert outcome_check(wanted, [marked])["citations"] == ["S1"]
    actual = request(WRONG.replace("8.1", "39.4"), BASE)
    assert outcome_check(actual, [marked]) is None


def test_missing_or_different_cure_dose_and_archive_do_not_match():
    wanted = request(WRONG, BASE)
    assert request(WRONG.replace("14 days", "90 days"), BASE) is None
    assert request(WRONG, {**BASE, "conditions": "unidentified concrete"}) is None
    assert request(WRONG, {**BASE, "units": "GPa"}) is None
    for text in (
        FORM + COMP + "\n\n" + FLEX, FORM + COMP + " " + FLEX.replace("14 days", "28 days"),
        FORM + COMP.replace("1.20", "2.20") + " " + FLEX, COMP + " " + FLEX,
        FORM + COMP.replace("was", "was required to be") + " " + FLEX,
    ):
        assert annotate([cite(text)], wanted) == [cite(text)]
    a = cite(FORM + COMP + " " + FLEX)
    b = cite(FORM + COMP + " " + FLEX, source_id="b", label="S2")
    assert annotate([a, b], wanted) == [a, b]
    assert annotate([cite(FORM + COMP), cite(FLEX, source_id="b")], wanted) == [
        cite(FORM + COMP), cite(FLEX, source_id="b")]
    draft = cite(FORM + COMP + " " + FLEX, origin="user_pdf")
    assert annotate([draft], wanted) == [draft]

    assert _annotate([a], wanted, {}) == [a]
