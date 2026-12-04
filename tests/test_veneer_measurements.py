"""Software-only boundary tests; scientific replay uses the published archive."""
from ares.veneer_measurements import POLICY, mismatch, paired_span, scope

FORM = ("The globally optimized formulation contained 15% of PET in the mixture, "
        "obtaining mechanical properties of masonry veneers.")
PAIR = "The flexural strength (four-point) was 1.48 MPa, and the compression strength was 3.96 MPa."
PREFIX = "Optimized recycled PET masonry veneers had a "


def candidate(quote, label="S1"):
    return {"quote": quote, "label": label, "veneer_measurement_pair": POLICY}


def test_pair_keeps_exact_same_paragraph_offsets():
    text = "Abstract\n\n" + FORM + " " + PAIR
    left, right, pair = paired_span(text)
    assert text[left:right] == FORM + " " + PAIR
    assert pair["flexural"] == "1.48" and pair["compression"] == "3.96"
    assert paired_span(FORM + "\n\n" + PAIR) is None
    assert paired_span(PAIR) is None
    assert paired_span(text + "\n\n" + FORM + " " + PAIR.replace("3.96", "2.96")) is None


def test_mismatch_only_binds_the_opposite_outcome_in_one_citation():
    citations = [candidate(FORM + " " + PAIR)]
    wrong = PREFIX + "compressive strength of 1.480 MPa."
    assert mismatch(wrong, citations)["citations"] == ["S1"]
    assert mismatch(PREFIX + "flexural strength of 1.48 MPa.", citations) is None
    assert mismatch(PREFIX + "compressive strength of 3.96 MPa.", citations) is None
    assert mismatch(PREFIX + "compressive strength of 2 MPa.", citations) is None
    assert scope(PREFIX + "compressive strength of 3.96 MPa after 90 days.") is None
    assert mismatch(wrong, citations + [candidate(FORM + " " + PAIR, "S2")]) is None
    assert mismatch(wrong, [candidate(FORM), candidate(PAIR, "S2")]) is None
    assert mismatch(wrong, [{"quote": FORM + " " + PAIR, "label": "S1"}]) is None
