"""Software fixtures only: the real published replay is a separate test command."""
from copy import deepcopy
from ares import curing_tables
from test_curing_tables import row

MIX = "Pervious concrete mix J4 with recycled coarse aggregate and polymer fibers"


def claim(age=28, specimen="J4"):
    material = MIX.replace("J4", specimen)
    return curing_tables.request(f"{material} had a compressive strength of 80 MPa at {age} days.", {
        "conditions": material, "units": "MPa", "outcome": "compressive strength", "timeframe": f"{age} days",
    })


def sources():
    text = (
        "We studied pervious concrete with recycled coarse aggregate and polymer fibers. "
        "The results of the 28 and 56 days compressive strength tests, summarized in Table 6, show a trend."
    )
    mix = [row("", "Natural Aggregate", "Recycled Aggregate"),
           row("Mix ID", "J1", "J4", "J5"),
           row("RCA (8/31.5 mm)", "-", "50", "-"),
           row("PF (54 mm)", "-", "2", "-"),
           row("RWA (2/5 mm)", "-", "-", "10")]
    mix[0][-1]["colspan"] = "2"
    results = [row("", "Natural Aggregate", "Recycled Aggregate"),
               row("Mix ID", "J1", "J4", "J5"),
               row("Compressive strength fcm [MPa]", "28 days", "70", "75", "76"),
               row("56 days", "77", "80", "85"),
               row("Tensile strength [MPa]", "28 days", "41", "42", "43")]
    results[0][0]["colspan"] = results[0][-1]["colspan"] = results[1][0]["colspan"] = "2"
    results[2][0]["rowspan"] = "2"
    document = {"original_sha256": "c" * 64, "tables": [
        {"id": "mix", "label": "Table 4", "rows": mix},
        {"id": "strength", "label": "Table 6", "rows": results},
    ]}
    return text, document


def test_strength_cells_are_anchored_to_the_source_table():
    text, document = sources()
    citations = [{"source_id": "source", "origin": "ncbi_oai_fulltext", "label": "S1"}]
    bound = curing_tables.annotate(citations, claim(), {"source": (text, document)})
    table = bound[0]["curing_table"]
    assert table["values"] == {"28": {"value": "75", "row": 3, "column": 4},
                               "56": {"value": "80", "row": 4, "column": 4}}
    assert table["formulation_table"]["column"] == 3
    assert "75" not in bound[0]["quote"] and "Table 6" in bound[0]["quote"]
    assert curing_tables.rank_findings(bound, [])[0]["measurements"] == ["75 MPa"]
    assert curing_tables.outcome_check(claim(), bound)["target"] == "strength, rows 3 and 4, column 4"


def test_missing_or_conflicting_source_bindings_abstain():
    text, document = sources()
    assert curing_tables.binding(text, document, claim(90)) is None
    assert curing_tables.binding(text, document, claim(specimen="J5")) is None
    assert curing_tables.binding(text.replace("Table 6", "Table 7"), document, claim()) is None
    for table, r, c, field, value in (
        (0, 3, 2, "text", "-"), (1, 1, 3, "text", "J4"),
        (1, 2, 0, "text", "Normalized compressive strength"),
        (1, 2, 3, "text", "n.a."), (1, 2, 3, "text_truncated", True),
        (1, 3, 0, "text", "28 days"),
    ):
        invalid = deepcopy(document)
        invalid["tables"][table]["rows"][r][c][field] = value
        assert curing_tables.binding(text, invalid, claim()) is None
