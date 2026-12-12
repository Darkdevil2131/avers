"""Software fixtures only. No scientific labels or measured study results."""
from copy import deepcopy
import pytest

from ares import claim_review, measurement_scope as scope, study_ranker
from ares.draft_review import draft_excerpts, layout_review, suggest_claims
from scripts.audit_jats_cell import locate

QUESTION = "The smartphone recorded fewer mean steps per day than the pedometer in adults."
PAIR = "The mean smartphone reading was 3 steps per day versus the pedometer at 4 steps per day."
OBS = "The instrument MIRI observed the source on 3 May 2001 at 2 micrometres."


def test_paired_quote_is_a_lead_not_a_direction():
    assert scope.preferred(QUESTION, PAIR)
    assert scope.screening_hold(QUESTION, PAIR) == "cohort_review_required"
    for change in (PAIR.replace("smartphone", "accelerometer"), "In children, " + PAIR,
                   "In a previous study, " + PAIR, PAIR.split(" versus")[0]):
        assert not scope.preferred(QUESTION, change)
        assert scope.screening_hold(QUESTION, change)


def test_body_comparison_excludes_abstract_and_rejects_ambiguity():
    text = PAIR + "\n\n" + PAIR
    a = {"start": 0, "end": len(PAIR), "kind": "p", "section": "abstract"}
    b = dict(a, start=len(PAIR)+2, end=len(text), section="body")
    assert scope.body_comparison(QUESTION, text, [a]) is None
    assert scope.body_comparison(QUESTION, text, [a, b]) == (b["start"], b["end"])
    assert scope.body_comparison(QUESTION, text, [dict(a, section="body"), b]) is None


@pytest.mark.parametrize("observed", ["NIRCam on 3 May 2001", "MIRI on 3 May 2002", "MIRI"])
def test_wrong_instrument_or_epoch_is_held(observed):
    statement = f"We observed this source using {observed} at 2 μm."
    assert not scope.preferred(OBS, statement)
    assert scope.screening_hold(OBS, statement) == "observation_review_required"


def test_order_is_stable_and_does_not_read_answer_value():
    a = "We observed the source using MIRI on May 3, 2001 at 5 µm."
    b = "We observed the source using MIRI on May 3, 2001 at 7 µm."
    assert scope.preferred(OBS, a)
    citation = dict(quote=a + " " + b, label="S1", source_id="s", start_offset=7,
                    title="Fixture", study_id="fixture", url="https://example.invalid")
    results = study_ranker.rank([citation], OBS, [0]*12, [0]*11, study_ranker.MEASUREMENT_POLICY)
    assert [r["statement"] for r in results] == [a, b]


@pytest.mark.parametrize("wrong", ["A_4% at 2 MPa", "A_1% at 2 kPa", "A_1% and A_4% at 2 MPa"])
def test_mixture_and_unit_require_review(wrong):
    assert scope.screening_hold("Sample A_1% at 2 MPa.", wrong) == "material_review_required"


def test_abstract_inside_full_text_cannot_supply_stance(monkeypatch):
    monkeypatch.setattr(claim_review, 'load', lambda: pytest.fail("abstract reached classifier"))
    c = dict(quote=PAIR, label="S1", source_id="s", start_offset=0, abstract_ranges=[[0, len(PAIR)]])
    item, = claim_review.screen([c], QUESTION)["items"]
    assert item["reason"] == "abstract_review_required"


def test_wrapped_qualifications_keep_coordinates_and_dont_repair_ocr():
    text = "4. Limitations\n   A mechanism could not be established in this group.\n\nThere was no significant difference (p> 0.07)"
    loc = dict(page=1, start=0, end=len(text), method="ocr")
    items, _ = draft_excerpts(text, [loc], quantitative=True)
    assert len(items) == 2
    assert items[0]["quote"].startswith("A mechanism")
    for item in suggest_claims(items, quantitative=True):
        assert item["suggested_claim"]
        assert item["quote"] == text[item["start_offset"]:item["end_offset"]]
    assert layout_review(text, {"locations": [loc], "page_count": 2}) == [
        {"page": 1, "reasons": ["ocr_check_original"]}, {"page": 2, "reasons": ["no_readable_text"]}]


def test_grouped_headers_do_not_collapse_mismatches_or_missing_cells():
    def cell(text, header=True, rows="1", columns="1"):
        return dict(text=text, header=header, rowspan=rows, colspan=columns, text_truncated=False)
    table = dict(id="fixture", label="Table 1", caption="Fixture", rows=[
        [cell("Row", rows="2"), cell("Pressure [Pa]", columns="2")],
        [cell("Day 1"), cell("Day 2")],
        [cell("A", False), cell("0", False), cell("n.a.", False)]])
    query = dict(row="A", headers=["Pressure [Pa]", "Day 1"], unit="Pa")
    assert locate(table, **query)["value"] == "0"
    for change in [dict(row="B"), dict(unit="MPa"), dict(headers=["Day 1"]),
                   dict(headers=["Pressure [Pa]", "Day 2"])]:
        assert locate(table, **{**query, **change}) is None
    duplicate = deepcopy(table)
    duplicate["rows"].append(table["rows"][-1])
    assert locate(duplicate, **query) is None
    table["rows"][2][2]["colspan"] = "1000"
    assert locate(table, **query) is None


def test_body_lead_binds_exact_unicode_span_and_verified_original():
    from hashlib import sha256
    from ares.replay import FORMAT, replay_markdown
    text = "µ " + PAIR
    digest = sha256(text.encode()).hexdigest()
    citation = dict(label="S1", start_offset=0, end_offset=1, source_id="s", digest=digest,
                    quote="µ", source_trace=dict(original_verified=True, archive_sha256="a"*64))
    pair = dict(source_id="s", digest=digest, quote=PAIR, start_offset=2, end_offset=len(text),
                citation="S1", archive_sha256="a"*64)
    for change in [dict(start_offset=1), dict(archive_sha256="b"*64), dict(citation="S2"),
                   dict(quote="edited", exclusions=["source-span-invalid"])]:
        report = dict(citations=[citation], retrieval=dict(paired_body_results=[dict(pair, **change)]))
        with pytest.raises(ValueError, match="Archived quote|Paired measurement"):
            replay_markdown(dict(format=FORMAT, report=report, sources={"s": dict(text=text, digest=digest)}))


@pytest.mark.parametrize(("wording", "premise"), [
    ("The iPhone recorded a higher mean daily step count than the pedometer.",
     "The mean daily step count was measured with an iPhone and a pedometer."),
    ("The pedometer recorded fewer average steps per day than the iPhone.",
     "The average steps per day were recorded with the iPhone and pedometer."),
    ("The mean per-day step count was higher with the iPhone than with the pedometer.",
     "The mean per-day step count was measured with the iPhone and a pedometer."),
])
def test_daily_count_phrases_cannot_score_methods_only_premise(monkeypatch, wording, premise):
    assert claim_review.topical_overlap(premise, wording)
    monkeypatch.setattr(claim_review, "load", lambda: pytest.fail("An unmeasured method reached the model"))
    c = dict(quote=premise, label="S1", source_id="s", start_offset=0)
    result = claim_review.screen([c], wording)
    assert result["scope_policy"] == scope.SCREEN_POLICY
    assert result["attempted"] == 0
    item, = result["items"]
    assert item["reason"] == "paired_measurement_review_required"


def test_daily_count_guard_leaves_matching_observation_eligible_and_ranker_unchanged(monkeypatch):
    question = "The smartphone recorded fewer mean daily steps than the pedometer."
    assert not scope.paired_request(question)  # unchanged ranking contract
    assert not scope.preferred(question, PAIR)
    assert scope.screening_hold(question, PAIR) is None
    assert scope.screening_hold(question, "In a prior study, " + PAIR) == "paired_measurement_review_required"
    monkeypatch.setattr(claim_review, "load", lambda: object())
    monkeypatch.setattr(claim_review, "classify", lambda *_args: "possible_support")
    result = claim_review.screen([dict(quote=PAIR, label="S1", source_id="s", start_offset=0)], question)
    assert result["attempted"] == 1
    assert result["items"][0]["reason"] == "model_prediction"


def test_average_daily_wording_finds_bound_rate_in_body_but_does_not_change_rank_policy():
    question = "The smartphone measured fewer average daily steps than the pedometer."
    assert not scope.paired_request(question)
    assert scope.paired_screen_request(question)
    assert not scope.preferred(question, PAIR)

    def find(text, section="body"):
        locations = [dict(section=section, kind="p", start=0, end=len(text))]
        return scope.body_comparison(question, text, locations)

    assert find(PAIR) == (0, len(PAIR))
    assert find(PAIR, "abstract") is None
    assert find("Our 12 smartphone and 13 pedometer participants measured mean steps per day "
                "and later reported mean steps per day.") is None
    assert find("In a previous study, " + PAIR) is None
    assert find("In children, " + PAIR) is None
    assert find(PAIR + " " + PAIR) is None
    assert find(PAIR.replace("pedometer", "accelerometer")) is None


def test_body_review_holds_unbounded_or_invalid_archive_descriptors():
    body = {"section": "body", "kind": "p", "start": 0, "end": len(PAIR)}
    assert scope.body_comparison(QUESTION, PAIR, [body] * 2001) is None
    assert scope.body_comparison(QUESTION, PAIR, [{**body, "end": len(PAIR)+1}]) is None
    assert scope.body_comparison(QUESTION, PAIR, [body, body]) == (0, len(PAIR))


def test_bioc_body_recovery_requires_a_results_paragraph_without_ambiguity():
    row = {"start": 0, "end": len(PAIR), "kind": "paragraph", "section": "RESULTS"}
    check = lambda locations: scope.body_comparison(QUESTION, PAIR, locations, policy=scope.BIOC_BODY_POLICY)
    assert scope.body_comparison(QUESTION, PAIR, [row]) is None
    assert check([row]) == (0, len(PAIR))
    for change in ({"section": "ABSTRACT"}, {"section": "DISCUSS"}, {"section": "METHODS"},
                   {"kind": "table"}, {"section": "body", "kind": "p"}):
        assert check([{**row, **change}]) is None
    duplicate = PAIR + "\n\n" + PAIR
    assert scope.body_comparison(
        QUESTION, duplicate, [row, {**row, "start":len(PAIR)+2, "end":len(duplicate)}],
        policy=scope.BIOC_BODY_POLICY,
    ) is None
