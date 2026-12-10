"""Parser and ranking fixtures only; these artificial values are not acceptance data."""
from copy import deepcopy
from ares import curing_tables as tables


def row(*texts):
    return [{"text": t, "rowspan": "1", "colspan": "1", "text_truncated": False} for t in texts]


def fixture():
    mix = [row("Concrete Type", "Plastic Aggregate", "Sample GroupID"),
           row("Type", "Bulk Volume Percentage"),
           row("PC—pervious concrete", "FPP—plasticfibers", "-", "Ref. PC_FPP_0%"),
           row("0.5%", "PC_FPP_0.5%")]
    mix[0][0]["rowspan"] = mix[0][2]["rowspan"] = "2"
    mix[0][1]["colspan"] = "2"
    mix[2][0]["rowspan"] = mix[2][1]["rowspan"] = "2"
    results = [
        row("Sample GroupID", "Compressive Strength [MPa]", "Normalized Compressive Strength [-]"),
        row("28 Days", "90 Days", "28 Days", "90 Days"),
        row("Ref. PC_FPP_0%", "75.5", "n.a.", "-", "-"),
        row("PC_FPP_0.5%", "80.0", "81.0", "1.06", "n.a."),
    ]
    results[0][0]["rowspan"] = "2"
    results[0][1]["colspan"] = results[0][2]["colspan"] = "2"
    doc = {"original_sha256": "b" * 64, "tables": [
        {"id": "mix", "label": "Table 1", "rows": mix},
        {"id": "results", "label": "Table 3", "rows": results},
    ]}
    text = ("It stabilized at 28 days, where the compressive strength values closely aligned "
            "(75.5 MPa for the control mix PC_FPP_0% and 80.0 MPa for the mix with plastic fibers PC_FPP_0.5%).")
    c = {"source_id": "source", "origin": "ncbi_oai_fulltext", "label": "S1"}
    return [c], {"source": (text, doc)}


def wanted(value, *, age="28", dose="0.5"):
    material = f"Pervious concrete with {dose}% plastic fibers and no silica fume or fly ash"
    return tables.request(f"{material} had a compressive strength of {value} MPa at {age} days.", {
        "conditions": material, "units": "MPa", "outcome": "compressive strength", "timeframe": f"{age} days",
    })


def test_binds_archive_prose_to_absolute_result_and_rejects_normalized_cells():
    citations, archive = fixture()
    claim = wanted("81.0")
    marked = tables.annotate(citations, claim, archive)
    assert len(marked) == 1
    c = marked[0]
    assert c["quote"] == archive["source"][0][c["start_offset"]:c["end_offset"]]
    assert c["curing_table"]["values"] == {"28": {"value": "80.0", "column": 2},
                                           "90": {"value": "81.0", "column": 3}}
    assert tables.rank_findings(marked, [])[0]["statement"] == c["quote"]
    assert tables.outcome_check(claim, marked)["code"] == "verify_curing_age"
    assert tables.outcome_check(wanted("80.0"), marked) is None
    # A normalized value in a different column never becomes the reported MPa.
    discrepancy = tables.outcome_check(wanted("1.06"), marked)
    assert discrepancy["code"] == "verify_reported_curing_value"
    assert "80.0 MPa at 28 days" in discrepancy["observed"]
    assert discrepancy["target"] == "results, logical row 4, column 2"


def test_reported_cell_flags_disagreement_but_not_rounding_or_unbound_evidence():
    citations, archive = fixture()
    claim = wanted("42.0")
    assert tables.outcome_check(claim, citations) is None
    marked = tables.annotate(citations, claim, archive)
    assert tables.outcome_check(claim, marked) == {
        "code": "verify_reported_curing_value", "citations": ["S1"],
        "observed": "Table 3 reports 80.0 MPa at 28 days for pc_fpp_0.5%; the draft says 42.0 MPa.",
        "action": "Check the draft value against this table cell. This discrepancy applies to the "
                  "cited experiment only; it does not rule out a different study or mix.",
        "target": "results, logical row 4, column 2",
    }
    assert tables.outcome_check(wanted("80.04"), marked) is None


def test_abstains_without_matching_archive_conditions_or_prose():
    citations, archive = fixture()
    for claim in (wanted("81.0", dose="0.6"), wanted("75.5", age="90")):
        assert tables.annotate(citations, claim, archive) == citations
    assert tables.annotate(citations, wanted("81.0"), {}) == citations
    for position, new in (
        ((0, 2, 0), {"text": "PC-SF—pervious concrete with silica fume"}),
        ((1, 1, 1), {"text": "28 Days"}),
        ((1, 3, 1), {"text": "99.5"}),
        ((1, 0, 1), {"colspan": "99"}),
        ((1, 3, 1), {"text_truncated": True}),
    ):
        changed = deepcopy(archive)
        ti, rr, cc = position
        changed["source"][1]["tables"][ti]["rows"][rr][cc].update(new)
        assert tables.annotate(citations, wanted("81.0"), changed) == citations


def test_discovery_query_uses_only_explicit_public_facets():
    question = "Pervious concrete with plastic fibers by bulk volume, compressive strength"
    assert tables.discovery_query(question) == '"pervious concrete" AND "plastic fibers" AND "bulk volume"'
    for shorter in ("pervious concrete with plastic fibers", "concrete with plastic fibers by bulk volume"):
        assert tables.discovery_query(shorter) == shorter


def test_unreported_control_is_separate_from_positive_measurement_binding():
    material = "Pervious concrete control mix without plastic fibers, silica fume or fly ash"
    quote = f"{material} had a compressive strength of 28.8 MPa at 90 days."
    context = {"conditions": material, "units": "MPa", "outcome": "compressive strength", "timeframe": "90 days"}
    assert tables.control_discovery_request(quote, context)
    assert tables.request(quote, context) is None
    assert tables.control_discovery_request(quote, dict(context, timeframe="28 days")) is None
    _, archive = fixture()
    doc = archive["source"][1]
    cell = tables.missing_control_cell(doc, "90")
    assert (cell["row"], cell["column"], cell["reported_marker"]) == (3, 3, "n.a.")
    assert tables.missing_control_cell(doc, "28") is None
    doc["tables"][1]["rows"][2][2]["text"] = ""
    assert tables.missing_control_cell(doc, "90") is None
    doc["tables"][1]["rows"][2][2]["text"] = "n.a."
    doc["tables"][0]["rows"][2][0]["text"] = "PC-SF—pervious concrete with silica fume"
    assert tables.missing_control_cell(doc, "90") is None
