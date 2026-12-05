"""Structural tests only; the real scientific source is exercised separately."""

from ares.sample_table import average_cells, requested_sample


def cell(text, rowspan="1"):
    return dict(text=text, text_truncated=False, header=False, rowspan=rowspan, colspan="1")


def tables():
    return [{"id": "t1", "label": "Table 1", "rows": [
        [cell("Sample"), cell("Individual reading"),
         cell("Average Value of the Thermal Conductivity Coefficient, λ [W/(m·K)]")],
        [cell("R6", "2"), cell("0.27"), cell("0.28", "2")],
        [cell("0.29")],
        [cell("R7"), cell("0.22"), cell("0.22")],
    ]}]


def test_row_spans_keep_the_average_distinct_from_readings():
    assert average_cells(tables(), "r6") == [
        {"table": "Table 1", "table_id": "t1", "row": 2, "column": 3,
         "sample": "R6", "value": "0.28"}
    ]
    assert average_cells(tables(), "r8") == []


def test_refuses_ambiguous_sample_wrong_unit_and_unlabeled_average():
    assert requested_sample("Average thermal conductivity of sample R6") == "r6"
    assert requested_sample("Average thermal conductivity of sample R6 versus sample R7") is None
    assert requested_sample("Thermal conductivity of sample R6") is None
    native = tables()
    native[0]["rows"][0][2]["text"] = "Average Value of the Thermal Conductivity Coefficient, λ [mW/(m·K)]"
    assert average_cells(native, "r6") == []
    native = tables()
    native[0]["rows"][3][0]["text"] = "R6"
    assert average_cells(native, "r6") == []


def test_comparison_needs_a_labeled_control_in_the_same_column_and_shared_method():
    from ares.sample_table import comparison_cells, wants_control_comparison

    label = "The traditional product (marked as WP) was the reference."
    method = "Thermal conductivity for the traditional product and modified samples used a plate apparatus."
    native = tables()
    native[0]["rows"][3][0]["text"] = "WP"
    verified = {"text": label + "\n" + method, "document": {"tables": native, "locations": [
        {"kind": "p", "start": 0, "end": len(label)},
        {"kind": "p", "start": len(label) + 1, "end": len(label) + 1 + len(method)},
    ]}}
    primary, = average_cells(native, "r6")
    assert wants_control_comparison("", "R6 had higher average thermal conductivity than the control.")
    pair = comparison_cells(verified, primary)
    assert pair["control"]["value"] == "0.22" and pair["relation"] == "higher"
    wrong_table = dict(primary, table_id="t2")
    assert comparison_cells(verified, wrong_table) is None
    verified["document"]["locations"].pop()
    assert comparison_cells(verified, primary) is None
