"""A narrow, table-backed check for measured curing results in pervious concrete."""
from decimal import Decimal
import json
import re
from .agents import select_findings
from .draft_review import DRAFT_INPUT_EXISTS, DRAFT_RATIONALE

POLICY = "pervious-concrete-curing-table-v1"
_NUM = r"[0-9]{1,5}(?:\.[0-9]{1,5})?"
_CLAIM = re.compile(
    rf"(?P<material>Pervious concrete with (?P<dose>{_NUM})% plastic fibers and no silica fume or fly ash)"
    rf" had a compressive strength of (?P<value>{_NUM}) MPa at (?P<age>[0-9]{{1,3}}) days\.", re.I)
_CONTROL_CLAIM = re.compile(
    rf"(?P<material>Pervious concrete control mix without plastic fibers, silica fume or fly ash)"
    rf" had a compressive strength of (?P<value>{_NUM}) MPa at (?P<age>[0-9]{{1,3}}) days\.", re.I)
_MIX_CLAIM = re.compile(
    rf"(?P<material>Pervious concrete mix (?P<mix>J[1-9][0-9]?) with recycled coarse aggregate and polymer fibers)"
    rf" had a compressive strength of (?P<value>{_NUM}) MPa at (?P<age>[0-9]{{1,3}}) days\.", re.I)
_AGE = re.compile(r"([1-9][0-9]{0,2}) days", re.I)
_TABLE_POINTER = re.compile(
    r"The results of the (?P<ages>[0-9, and]{3,45}) days compressive strength tests, summarized in "
    r"(?P<label>Table [1-9][0-9]{0,2})", re.I)
_SAMPLE = re.compile(r"pc_fpp_([0-9]{1,5}(?:\.[0-9]{1,5})?)%", re.I)
_QUOTE = re.compile(
    rf"at (?P<age>[0-9]{{1,3}}) days, where the compressive strength values closely aligned \("
    rf"{_NUM} MPa for the control mix PC_FPP_0% and (?P<value>{_NUM}) MPa "
    rf"for the mix with plastic fibers (?P<sample>PC_FPP_{_NUM}%)\)", re.I)
_ARCHIVES = {"ncbi_oai_fulltext", "europepmc_fulltext"}


def _normal(value):
    return " ".join(value.casefold().split())


def _request_with_context(match, fingerprint):
    if not match or fingerprint.get("units") != "MPa":
        return None
    if (_normal(fingerprint.get("outcome", "")) != "compressive strength"
            or _normal(fingerprint.get("timeframe", "")) != f'{match["age"]} days'
            or _normal(fingerprint.get("conditions", "")) != _normal(match["material"])):
        return None
    return match


def request(statement, fingerprint):
    return _request_with_context(
        _CLAIM.fullmatch(statement.strip()) or _MIX_CLAIM.fullmatch(statement.strip()), fingerprint)


def control_discovery_request(statement, fingerprint):
    # The control can share the experiment's public discovery facets without
    # borrowing a measured cell or triggering the fiber-mix table binding.
    return _request_with_context(_CONTROL_CLAIM.fullmatch(statement.strip()), fingerprint)


def _grid(table):
    """Expand bounded HTML-like JATS spans; refuse gaps, overlaps and clipping."""
    rows = table["rows"]
    if not 2 < len(rows) <= 64:
        return []
    occupied = {}
    for r, row in enumerate(rows):
        c = 0
        for cell in row:
            for _ in range(24):
                if (r, c) not in occupied:
                    break
                c += 1
            spans = (cell["rowspan"], cell["colspan"])
            if cell["text_truncated"] or any(not re.fullmatch(r"[1-9][0-9]?", x) for x in spans):
                return []
            height, width = map(int, spans)
            if r + height > len(rows) or c + width > 24:
                return []
            for rr in range(r, r + height):
                for cc in range(c, c + width):
                    if (rr, cc) in occupied:
                        return []
                    occupied[rr, cc] = (_normal(cell["text"]), r, c)
            c += width
    if not occupied:
        return []
    width = 1 + max(c for _, c in occupied)
    if len(occupied) != len(rows) * width:
        return []
    return [[occupied[r, c] for c in range(width)] for r in range(len(rows))]


def _tables(tables, wanted):
    formulations, results = [], []
    for table in tables:
        if not table.get("id") or not table.get("label"):
            continue
        grid = _grid(table)
        if not grid:
            continue
        h1, h2 = ([cell[0] for cell in row] for row in grid[:2])
        if (h1 == ["concrete type", "plastic aggregate", "plastic aggregate", "sample groupid"]
                and h2 == ["concrete type", "type", "bulk volume percentage", "sample groupid"]):
            for row in grid[2:]:
                kind, fiber, dose, specimen = (cell[0] for cell in row)
                sample = _SAMPLE.fullmatch(specimen)
                if (kind == "pc—pervious concrete" and fiber.replace(" ", "") == "fpp—plasticfibers"
                        and sample and re.fullmatch(rf"{_NUM}%", dose)
                        and Decimal(dose[:-1]) == Decimal(sample[1]) == Decimal(wanted["dose"])):
                    formulations.append((specimen, dose))
        if h1[0] != "sample groupid" or h2[0] != "sample groupid":
            continue
        columns = {}
        clash = False
        for col, (metric, age) in enumerate(zip(h1, h2, strict=True)):
            epoch = re.fullmatch(r"([0-9]{1,3}) days", age)
            if metric == "compressive strength [mpa]" and epoch:
                if epoch[1] in columns:
                    clash = True
                columns[epoch[1]] = col
        if not clash and wanted["age"] in columns:
            results.append((table, grid, columns))
    if len(formulations) != 1:
        return None
    specimen, bulk_dose = formulations[0]
    matches = []
    for table, grid, columns in results:
        for r, row in enumerate(grid[2:], 2):
            if row[0] != (specimen, r, 0):
                continue
            values = {}
            for age, c in columns.items():
                val, physical_r, physical_c = row[c]
                if physical_r == r and physical_c == c and re.fullmatch(_NUM, val):
                    values[age] = {"value": val, "column": c + 1}
            if wanted["age"] in values:
                matches.append({"id": table["id"], "label": table["label"], "row": r + 1,
                                "specimen": specimen, "bulk_dose": bulk_dose, "values": values,
                                "requested_age": wanted["age"]})
    return matches[0] if len(matches) == 1 else None


def _mix_columns(tables, wanted):
    """Bind explicit sample ID to composition, then absolute MPa cells."""
    sample = _normal(wanted["mix"])
    formulations, results = [], []
    for table in tables:
        if not table.get("id") or not table.get("label"):
            continue
        matrix = _grid(table)
        if not matrix:
            continue
        heading, mix_ids = ([c[0] for c in row] for row in matrix[:2])
        if mix_ids[0] != "mix id" or mix_ids.count(sample) != 1:
            continue
        c = mix_ids.index(sample)
        if c < 1 or heading[c] != "recycled aggregate" or matrix[1][c][1:] != (1, c):
            continue
        rows = matrix[2:]
        if mix_ids[1] != "mix id":
            material = {}
            for r, row in enumerate(rows, 2):
                tag = row[0][0]
                if tag not in {"rca (8/31.5 mm)", "pf (54 mm)", "rwa (2/5 mm)"}:
                    continue
                if tag in material or row[0][1:] != (r, 0) or row[c][1:] != (r, c):
                    break
                material[tag] = row[c][0]
            else:
                if (set(material) == {"rca (8/31.5 mm)", "pf (54 mm)", "rwa (2/5 mm)"}
                        and all(re.fullmatch(_NUM, material[tag]) and Decimal(material[tag]) > 0
                                for tag in ("rca (8/31.5 mm)", "pf (54 mm)"))
                        and material["rwa (2/5 mm)"] in {"-", "0"}):
                    formulations.append({"id": table["id"], "label": table["label"], "column": c + 1})
            continue
        if c < 2:
            continue
        ages = set()
        values = {}
        for r, row in enumerate(rows, 2):
            if not re.fullmatch(r"compressive strength(?: fcm)? \[mpa\]", row[0][0]):
                continue
            age = _AGE.fullmatch(row[1][0])
            if not age or age[1] in ages or row[1][1:] != (r, 1):
                break
            ages.add(age[1])
            value = row[c][0]
            if row[c][1:] == (r, c) and re.fullmatch(_NUM, value):
                values[age[1]] = {"value": value, "row": r + 1, "column": c + 1}
        else:
            if wanted["age"] in values and len(values) >= 2:
                results.append((table, values, ages))
    if len(formulations) != 1 or len(results) != 1:
        return None
    table, values, ages = results[0]
    return {"id": table["id"], "label": table["label"], "specimen": wanted["mix"].upper(),
            "values": values, "requested_age": wanted["age"], "layout": "specimen_columns",
            "formulation_table": formulations[0]}, ages


def matching_prose(statement, wanted):
    """A collected copy must mention the requested mix and age, not the draft value."""
    if wanted.groupdict().get("mix"):
        normal = _normal(statement)
        if not all(part in normal for part in ("pervious concrete", "recycled coarse aggregate", "polymer fibers")):
            return []
        return [m for m in _TABLE_POINTER.finditer(statement) if wanted["age"] in re.findall(r"\d+", m["ages"])]
    return [match for match in _QUOTE.finditer(statement)
            if match["age"] == wanted["age"]
            and Decimal(_SAMPLE.fullmatch(match["sample"])[1]) == Decimal(wanted["dose"])]


def binding(text, document, wanted):
    digest = document.get("original_sha256", "")
    if (document.get("tables_bounded") or len(text) > 250_000
            or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        return None
    if wanted.groupdict().get("mix"):
        matched = _mix_columns(document.get("tables", []), wanted)
        if not matched:
            return None
        bound, ages = matched
        anchors = [m for m in matching_prose(text, wanted)
                   if _normal(m["label"]) == _normal(bound["label"])
                   and set(re.findall(r"\d+", m["ages"])) == ages]
        if len(anchors) != 1:
            return None
        anchor, = anchors
        end = text.find(".", anchor.end(), min(len(text), anchor.end() + 220))
        if end < 0:
            return None
        return anchor.start(), end + 1, {**bound, "policy": POLICY, "archive_sha256": digest}
    bound = _tables(document.get("tables", []), wanted)
    if not bound:
        return None
    expected = bound["values"][wanted["age"]]["value"]
    matches = [match for match in matching_prose(text, wanted)
               if _normal(match["sample"]) == bound["specimen"]
               and Decimal(match["value"]) == Decimal(expected)]
    if len(matches) != 1:
        return None
    match, = matches
    return match.start(), match.end(), {**bound, "policy": POLICY, "archive_sha256": digest}


def recover_passage(db, project_id, passages, source_id, excluded_digest, wanted, limit=8):
    """Reserve one existing slot for the verified live archive if ranking omitted it."""
    if not source_id or any(p["source_id"] == source_id for p in passages):
        return passages
    archive = db.execute(f"""
        SELECT s.id AS source_id,s.project_id,s.digest,s.url,s.license_status,s.created_at AS retrieved_at,
               s.text,d.title,d.study_id,d.origin,o.metadata,
               coalesce((SELECT max(sr.id) FROM source_reviews sr WHERE sr.source_id=s.id),0) AS review_version
        FROM sources s JOIN source_details d ON d.source_id=s.id JOIN documents o ON o.source_id=s.id
        WHERE s.project_id=? AND s.id=? AND s.digest<>?
          AND NOT {DRAFT_INPUT_EXISTS}
          AND coalesce((SELECT sr.status FROM source_reviews sr WHERE sr.source_id=s.id
                        ORDER BY sr.id DESC LIMIT 1),'active')='active'
    """, (project_id, source_id, excluded_digest or "", DRAFT_RATIONALE)).fetchone()
    if not archive:
        return passages
    scoped = dict(archive)
    text, document = scoped.pop("text"), json.loads(scoped.pop("metadata"))
    result = binding(text, document, wanted)
    if not result:
        return passages
    left, right, _ = result
    # Retain the surrounding subject for the ordinary draft context check.
    left, right = max(0, left - 420), min(len(text), right + 140)
    return [dict(scoped, start_offset=left, end_offset=right, text=text[left:right]), *passages][:limit]


def annotate(citations, wanted, verified_sources):
    if wanted is None:
        return citations
    matches = []
    seen = set()
    for citation in citations:
        sid = citation["source_id"]
        if sid in seen or sid not in verified_sources or citation["origin"] not in _ARCHIVES:
            continue
        seen.add(sid)
        text, document = verified_sources[sid]
        result = binding(text, document, wanted)
        if result:
            left, right, location = result
            matches.append((citation, {**citation, "quote": text[left:right], "text": text[left:right],
                                       "start_offset": left, "end_offset": right, "curing_table": location}))
    if len(matches) != 1:
        return citations
    old, new = matches[0]
    return [new if c is old else c for c in citations]


def _marked(citations):
    return next((c for c in citations if c.get("curing_table", {}).get("policy") == POLICY), None)


def rank_findings(citations, ranked):
    citation = _marked(citations)
    if citation is None:
        return ranked
    row = citation["curing_table"]
    age = row["requested_age"]
    value = row["values"][age]
    if row.get("layout") == "specimen_columns":
        locator = (f'{row["label"]}, {row["id"]}, row {value["row"]}, column {value["column"]}: '
                   f'{row["specimen"]}, {age} days. The quotation points to the table; the value is in the source cell.')
    else:
        locator = (f'{row["label"]}, {row["id"]}, logical row {row["row"]}, '
                   f'column {value["column"]}: {row["specimen"]}, {age} days. '
                   f'Fiber dose is {row["bulk_dose"]} by bulk volume.')
    entry = {
        **{k: citation[k] for k in ("source_id", "start_offset", "end_offset")},
        "citation": citation["label"], "statement": citation["quote"], "method": POLICY,
        "measurements": [f'{value["value"]} MPa'], "study_design": None,
        "context_verified": False, "status": "candidate",
        "limitations": [locator],
    }
    return select_findings([entry, *(f for f in ranked if f["citation"] != citation["label"])],
                           citations, diversify=False)


def outcome_check(wanted, citations):
    citation = _marked(citations)
    if wanted is None or citation is None:
        return None
    row = citation["curing_table"]
    selected = row["values"][wanted["age"]]
    claimed = Decimal(wanted["value"])
    alternatives = [(age, cell) for age, cell in row["values"].items()
                    if age != wanted["age"] and Decimal(cell["value"]) == claimed]
    published = Decimal(selected["value"])
    if published == claimed:
        return None
    if len(alternatives) != 1:
        # Flag only discrepancies that cannot be explained by rounding at the
        # displayed precision of either number. This is not a statistical test.
        half = Decimal("0.5")
        rounding_span = half.scaleb(published.as_tuple().exponent) + half.scaleb(claimed.as_tuple().exponent)
        if abs(published - claimed) <= rounding_span:
            return None
        row_number = selected["row"] if row.get("layout") == "specimen_columns" else row["row"]
        target = f'{row["id"]}, logical row {row_number}, column {selected["column"]}'
        return {
            "code": "verify_reported_curing_value", "citations": [citation["label"]],
            "observed": f'{row["label"]} reports {selected["value"]} MPa at {wanted["age"]} days '
                        f'for {row["specimen"]}; the draft says {wanted["value"]} MPa.',
            "action": "Check the draft value against this table cell. This discrepancy applies to the "
                      "cited experiment only; it does not rule out a different study or mix.",
            "target": target,
        }
    other_age, other = alternatives[0]
    if row.get("layout") == "specimen_columns":
        target = f'{row["id"]}, rows {selected["row"]} and {other["row"]}, column {selected["column"]}'
    else:
        target = f'{row["id"]}, logical row {row["row"]}, columns {selected["column"]} and {other["column"]}'
    return {
        "code": "verify_curing_age", "citations": [citation["label"]],
        "observed": f'{row["label"]} reports {selected["value"]} MPa at {wanted["age"]} days '
                    f'and {other["value"]} MPa at {other_age} days for {row["specimen"]}.',
        "action": "Check whether the draft transferred the strength from a different curing age.",
        "target": target,
    }


def discovery_query(question):
    """Match explicit public search facets instead of passing a prose query."""
    phrases = ("pervious concrete", "plastic fibers", "bulk volume")
    words = " " + " ".join(re.findall(r"[a-z]+", question.casefold())) + " "
    if all(f" {phrase} " in words for phrase in phrases):
        return " AND ".join(f'"{phrase}"' for phrase in phrases)
    return question


def control_prose_for_lookup(text):
    # This is only a source-discovery gate. A BioC passage cannot itself
    # verify the missing result; that requires the same paper's native XML.
    normal = _normal(text)
    return all(phrase in normal for phrase in
               ("pervious concrete", "compressive strength", "control mix pc_fpp_0%"))


def missing_control_cell(document, age):
    """Only a publisher's explicit unavailable marker in the exact control row."""
    if document.get("tables_bounded"):
        return None
    control = "ref. pc_fpp_0%"
    formulations, matches = [], []
    for table in document.get("tables", []):
        matrix = _grid(table)
        if not matrix or not table.get("id") or not table.get("label"):
            continue
        h1, h2 = ([field[0] for field in row] for row in matrix[:2])
        if (h1 == ["concrete type", "plastic aggregate", "plastic aggregate", "sample groupid"]
                and h2 == ["concrete type", "type", "bulk volume percentage", "sample groupid"]):
            formulations.extend(table for r, row in enumerate(matrix[2:], 2)
                                if [cell[0] for cell in row]
                                == ["pc—pervious concrete", "fpp—plasticfibers", "-", control]
                                and row[3][1:] == (r, 3))
        if h1[0] != "sample groupid" or h2[0] != "sample groupid":
            continue
        columns = [c for c, (metric, header) in enumerate(zip(h1, h2, strict=True))
                   if metric == "compressive strength [mpa]" and header == f"{age} days"]
        targets = [r for r, row in enumerate(matrix[2:], 2) if row[0][0] == control]
        if len(columns) != 1 or len(targets) != 1:
            continue
        r, c = targets[0], columns[0]
        value, rr, cc = matrix[r][c]
        if matrix[r][0][1:] == (r, 0) and (rr, cc) == (r, c):
            matches.append((table, r, c, value))
    if len(formulations) != 1 or len(matches) != 1:
        return None
    table, r, c, value = matches[0]
    if value not in {"n.a.", "not available", "not reported"}:
        return None
    return {"table": table["label"], "table_id": table["id"], "sample": "Ref. PC_FPP_0%",
            "age_days": int(age), "row": r + 1, "column": c + 1, "reported_marker": value}


def control_gap_action(wanted, citations, verified_sources):
    if wanted is None:
        return None
    matches = []
    seen = set()
    for citation in citations:
        sid = citation["source_id"]
        if sid in seen or sid not in verified_sources:
            continue
        seen.add(sid)
        trace = citation["source_trace"]
        document = verified_sources[sid][1]
        cell = missing_control_cell(document, wanted["age"])
        if cell:
            matches.append((citation, trace, cell))
    if len(matches) != 1:
        return None
    citation, trace, cell = matches[0]
    locator = f'{cell["table"]}, row {cell["row"]}, column {cell["column"]} (including headers)'
    url = f'{citation["url"].split("#", 1)[0]}#{cell["table_id"]}'
    return {"code": "verify_unreported_control_age", "citations": [citation["label"]],
            "observed": f'The paper marks the {cell["age_days"]}-day compressive strength for '
                        f'{cell["sample"]} as {cell["reported_marker"]} ({locator}).',
            "action": "Find a measurement for the same no-fiber mix at that curing age. "
                      "This unavailable cell does not establish that the draft claim is false.",
            "target": f"{url} · {locator}",
            "table_cell": {**cell, "url": url, "archive_sha256": trace["archive_sha256"]}}
