"""A narrow, table-backed check for blended age results in pervious concrete."""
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
_SAMPLE = re.compile(r"pc_fpp_([0-9]{1,5}(?:\.[0-9]{1,5})?)%", re.I)
_QUOTE = re.compile(
    rf"at (?P<age>[0-9]{{1,3}}) days, where the compressive strength values closely aligned \("
    rf"{_NUM} MPa for the control mix PC_FPP_0% and (?P<value>{_NUM}) MPa "
    rf"for the mix with plastic fibers (?P<sample>PC_FPP_{_NUM}%)\)", re.I)
_ARCHIVES = {"ncbi_oai_fulltext", "europepmc_fulltext"}


def _normal(value):
    return " ".join(value.casefold().split())


def request(statement, fingerprint):
    match = _CLAIM.fullmatch(statement.strip())
    if not match or fingerprint.get("units") != "MPa":
        return None
    if (_normal(fingerprint.get("outcome", "")) != "compressive strength"
            or _normal(fingerprint.get("timeframe", "")) != f'{match["age"]} days'
            or _normal(fingerprint.get("conditions", "")) != _normal(match["material"])):
        return None
    return match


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


def matching_prose(statement, wanted):
    """A collected copy must mention the requested mix and age, not the draft value."""
    return [match for match in _QUOTE.finditer(statement)
            if match["age"] == wanted["age"]
            and Decimal(_SAMPLE.fullmatch(match["sample"])[1]) == Decimal(wanted["dose"])]


def binding(text, document, wanted):
    digest = document.get("original_sha256", "")
    if (document.get("tables_bounded") or len(text) > 250_000
            or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        return None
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
    entry = {
        **{k: citation[k] for k in ("source_id", "start_offset", "end_offset")},
        "citation": citation["label"], "statement": citation["quote"], "method": POLICY,
        "measurements": [f'{value["value"]} MPa'], "study_design": None,
        "context_verified": False, "status": "candidate",
        "limitations": [f'{row["label"]}, {row["id"]}, logical row {row["row"]}, '
                        f'column {value["column"]}: {row["specimen"]}, {age} days. '
                        f'Fiber dose is {row["bulk_dose"]} by bulk volume.'],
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
    if Decimal(selected["value"]) == claimed or len(alternatives) != 1:
        return None
    other_age, other = alternatives[0]
    return {
        "code": "verify_curing_age", "citations": [citation["label"]],
        "observed": f'{row["label"]} reports {selected["value"]} MPa at {wanted["age"]} days '
                    f'and {other["value"]} MPa at {other_age} days for {row["specimen"]}.',
        "action": "Check whether the draft transferred the strength from a different curing age.",
        "target": f'{row["id"]}, logical row {row["row"]}, columns {selected["column"]} and {other["column"]}',
    }
