"""Find a requested measured average in a verified native paper table."""

from decimal import Decimal
import re
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException

from .curing_tables import _grid
from .documents import parse_jats, parse_pmc_record
from .source_artifacts import verified_artifact

_SAMPLE = re.compile(r"\bsample\s+([a-z0-9][a-z0-9_-]{0,23})\b", re.I)
_SAMPLE_KEY = re.compile(r"(?=.*[a-z])(?=.*[0-9])[a-z0-9_-]{2,24}")
_MEASURE = re.compile(r"\baverage(?:\s+value\s+of\s+the)?\s+thermal conductivity\b", re.I)
_HEADER = re.compile(r"average value of the thermal conductivity coefficient, λ \[w/\(m·k\)\]")
_VALUE = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,9})?")
_CONTROL = re.compile(
    r"\b(?:traditional product|control sample|reference sample)(?: obtained)? "
    r"\((?:marked|labeled|labelled|designated) as ([a-z0-9][a-z0-9_-]{0,23})\)", re.I)
_DRAFT_DIRECTION = re.compile(
    r"Sample ([a-z0-9][a-z0-9_-]{0,23}) [^.!?\r\n]{1,100}? had (lower|higher) "
    r"average thermal conductivity than the control\.", re.I)
_COMPARISON = re.compile(r"\b(?:control|traditional product|reference sample)\b", re.I)
_METHOD = re.compile(r"\b(?:plate apparatus|heat[- ]flow meter|guarded hot plate)\b", re.I)
_ARCHIVES = {"ncbi_oai_fulltext", "europepmc_fulltext"}


def requested_sample(question):
    names = {m.casefold() for m in _SAMPLE.findall(question)}
    left = next(iter(names)) if len(names) == 1 else ""
    return left if _MEASURE.search(question) and _SAMPLE_KEY.fullmatch(left) else None


def average_cells(tables, sample):
    if not isinstance(tables, list):
        return []
    matches = []
    for table in tables:
        grid = _grid(table)
        if not grid or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", table.get("id") or ""):
            continue
        if not re.fullmatch(r"Table [1-9][0-9]{0,2}", table.get("label", "")):
            continue
        header = grid[0]
        if header[0] != ("sample", 0, 0):
            continue
        columns = [c for c, (text, rr, cc) in enumerate(header) if (rr, cc) == (0, c) and _HEADER.fullmatch(text)]
        if len(columns) != 1:
            continue
        column, = columns
        anchors = {row[0][1:] for row in grid[1:] if row[0][0] == sample}
        if len(anchors) != 1:
            continue
        row, c = anchors.pop()
        value, physical_row, physical_column = grid[row][column]
        if c == 0 and (physical_row, physical_column) == (row, column) and _VALUE.fullmatch(value):
            matches.append({"table": table["label"], "table_id": table["id"], "row": row + 1,
                            "column": column + 1, "sample": sample.upper(), "value": value})
    return matches


def wants_control_comparison(question, statement):
    return any(_MEASURE.search(text) and _COMPARISON.search(text) for text in (question, statement))


def comparison_cells(verified, primary):
    """Require the paper's comparator designation, shared method and one native column."""
    doc, source = verified["document"], verified["text"]
    # Exact original character spans, not reconstructed quotations.
    labels, methods = [], []
    for p in doc.get("locations", []):
        if p["kind"] != "p":
            continue
        lo, hi = p["start"], p["end"]
        paragraph = source[lo:hi]
        labels.extend((m[1].casefold(), lo + m.start(), lo + m.end()) for m in _CONTROL.finditer(paragraph))
        if (re.search(r"\bthermal conductivity\b", paragraph, re.I) and _COMPARISON.search(paragraph)
                and re.search(r"\bmodified\b", paragraph, re.I) and (method := _METHOD.search(paragraph))):
            methods.append((lo, hi, method.group()))
    if len({key for key, _, _ in labels}) != 1 or len(methods) != 1:
        return None
    comparator, start, end = labels[0]
    if comparator == primary["sample"].casefold():
        return None
    cells = average_cells(doc["tables"], comparator)
    if len(cells) != 1:
        return None
    control, = cells
    if (primary["table_id"], primary["column"]) != (control["table_id"], control["column"]):
        return None
    left, right = Decimal(primary["value"]), Decimal(control["value"])
    direction = "lower" if left < right else "higher" if left > right else "equal"
    lo, hi, instrument = methods[0]
    return {"control": control, "relation": direction,
            "control_designation": {"start_offset": start, "end_offset": end},
            "method": {"instrument": instrument, "start_offset": lo, "end_offset": hi}}


def review_action(sample, citations, archive_documents, *, compare_control=False, statement=""):
    if not sample:
        return None
    matches = []
    seen = set()
    for citation in citations:
        sid = citation["source_id"]
        if sid in seen or sid not in archive_documents or citation["origin"] not in _ARCHIVES:
            continue
        seen.add(sid)
        document = archive_documents[sid]
        trace = citation["source_trace"]
        if document.get("tables_bounded") or not average_cells(document.get("tables"), sample):
            continue
        # Reparse exact archived bytes before trusting a derived table coordinate.
        try:
            original = verified_artifact({"format": "xml", "sha256": trace["archive_sha256"]}, document)
            parser = parse_pmc_record if citation["origin"] == "ncbi_oai_fulltext" else parse_jats
            verified = parser(original, document["requested_pmcid"])
        except (ValueError, KeyError, TypeError, ParseError, DefusedXmlException):
            continue
        native = verified["document"]
        if (native.get("tables_bounded") or verified["study_id"] != citation["study_id"]
                or verified["license_status"] != citation["license_status"]):
            continue
        matches.extend((citation, cell, verified) for cell in average_cells(native.get("tables"), sample))
    if len(matches) != 1:
        return None
    citation, cell, verified = matches[0]
    fragment_url = f'{citation["url"].split("#", 1)[0]}#{cell["table_id"]}'
    locator = f'{cell["table"]}, row {cell["row"]}, column {cell["column"]} (including headers)'
    action = {"code": "verify_sample_table_average", "citations": [citation["label"]],
            "observed": f'Sample {cell["sample"]}: the average thermal conductivity cell reports '
                        f'{cell["value"]} W/(m·K) ({locator}).',
            "action": "Check the sample and conditions in the original table before using this value. "
                      "The reported average is distinct from an individual reading.",
            "target": f'{fragment_url} · {locator}',
            "table_cell": {**cell, "unit": "W/(m·K)", "url": fragment_url, "archive_sha256": citation["source_trace"]["archive_sha256"]}}
    if not compare_control:
        return action
    comparison = comparison_cells(verified, cell)
    if not comparison:
        action["action"] += " The comparison is unresolved: locate the original control designation, shared test method and control cell."
        return action
    control = comparison["control"]
    relation = {"lower": "lower than", "higher": "higher than", "equal": "equal to"}[comparison["relation"]]
    action.update(code="verify_sample_control_comparison",
                  observed=(f'In this experiment, the reported average for {cell["sample"]} '
                            f'({cell["value"]} W/(m·K)) was {relation} the control {control["sample"]} '
                            f'({control["value"]} W/(m·K)). {cell["table"]}, rows {cell["row"]} and '
                            f'{control["row"]}, column {cell["column"]} (including headers).'),
                  action=(f'The paper describes a shared {comparison["method"]["instrument"]} test. '
                          'Apply the comparison only to these specimens and reported conditions; '
                          'it is not independent replication or a scientific verdict.'),
                  target=(f'{fragment_url} · {cell["table"]}, rows {cell["row"]} and {control["row"]}, '
                          f'column {cell["column"]} (including headers).'),
                  table_comparison=comparison)
    # Recognize only the simple directional draft form. No generalized stance.
    claim = _DRAFT_DIRECTION.fullmatch(statement.strip())
    if claim and claim[1].casefold() == sample and comparison["relation"] in {"lower", "higher"}:
        opposite = claim[2].casefold() != comparison["relation"]
        comparison["draft_direction"] = claim[2].casefold()
        comparison["opposite_to_draft_wording"] = opposite
        if opposite:
            action["action"] += " The draft states the opposite direction. Check that it refers to this experiment before revising."
    return action


def unresolved_action(sample):
    return {"code": "sample_table_average_unresolved", "citations": [],
            "observed": f'No unique verified average thermal conductivity cell was located for sample {sample.upper()}.',
            "action": "Find the original table with this specimen, a separately labeled average column "
                      "and units. A nearby reading or another specimen does not settle the question.",
            "target": "original measurement table"}
