"""Check strength labels against one fully specified row in an open JATS archive."""
from dataclasses import dataclass
from decimal import Decimal
import json
import re
import unicodedata

from .agents import select_findings
from .draft_review import screen_draft_citation

POLICY = "same-specimen-strength-row-v1"
_NUMBER = r"[0-9]{1,6}(?:,[0-9]{3})*(?:\.[0-9]{1,6})?"
_OUTCOME = r"(?:tensile|flexural|compressive|bending) (?:strength|modulus)"
_CLAIM = re.compile(
    rf"(?:the )?(?P<material>.+?) (?:showed|had) a (?P<outcome>{_OUTCOME}) of (?P<value>{_NUMBER}) (?P<unit>MPa|GPa)\.?$",
    re.I,
)
_SPECIMEN = re.compile(r"(?P<material>.+?),\s*(?:sample|specimen) (?P<sample>[a-z0-9-]{1,16})", re.I)
_HEADER = re.compile(r"(?P<name>.+?)\s*\((?P<unit>[^()]+)\)")
_SAMPLE_HEADER = re.compile(r"(?:sample|specimen)(?:\s*(?:no\.?|number|id))?", re.I)
_CELL = re.compile(rf"(?P<value>{_NUMBER})(?:\s*±\s*{_NUMBER})?")
_CONDITIONING = re.compile(r"specimens conditioned at ([^.!?]{3,90})", re.I)
_METHOD = re.compile(r"(ASTM [A-Z]\s*[0-9]+-[0-9]{4}) ([a-z]+) testing, ([0-9.]+) mm/min", re.I)
_UNTESTED = re.compile(r"(?P<claim>.+) (?P<condition>after [0-9]+ (?:hours?|days?|months?|years?) of [^.]{1,100})\.", re.I)
_LIST = re.compile(
    rf"\bThe (?P<head>{_OUTCOME}(?:, (?:and )?{_OUTCOME}| and {_OUTCOME}){{1,7}})"
    rf" of the (?P<context>(?:sample|specimen) [^\n]{{1,140}}?)"
    r" (?:were found to be|were measured as|were) "
    rf"(?P<values>{_NUMBER} (?:MPa|GPa)(?:, (?:and )?{_NUMBER} (?:MPa|GPa)| and {_NUMBER} (?:MPa|GPa)){{1,7}})"
    r"[,]? respectively\b", re.I,
)
_LIMIT = "These cells apply only to the matched specimen and recorded test conditions. They do not establish a result at another exposure, age, or test method."


@dataclass(frozen=True)
class Request:
    outcome: str
    value: Decimal
    unit: str
    sample: str
    conditions: frozenset[str]
    conditioning: str
    subject: str
    standard: str
    speed: str


def _normalized(text):
    folded = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return re.sub(r"(?<=\d)\s+°(?=\s|$)", "°", folded)


def _number(text):
    return Decimal(text.replace(",", ""))


def request(statement, fingerprint):
    claim = _CLAIM.fullmatch(statement.strip())
    specimen = _SPECIMEN.fullmatch(fingerprint.get("population_or_material", "").strip())
    conditioning = _CONDITIONING.fullmatch(fingerprint.get("timeframe", "").strip())
    method = _METHOD.fullmatch(fingerprint.get("measurement", "").strip())
    conditions = frozenset(_normalized(part) for part in fingerprint.get("conditions", "").split(",") if part.strip())
    subject = fingerprint.get("subject", "").strip()
    if not (claim and specimen and conditioning and method and conditions and subject
            and _normalized(claim["material"]) == _normalized(specimen["material"])
            and claim["outcome"].casefold() == fingerprint.get("outcome", "").casefold()
            and claim["outcome"].casefold().endswith(" strength")
            and claim["outcome"].casefold().startswith(method[2].casefold() + " ")
            and claim["unit"] in {"MPa", "GPa"} and claim["unit"] == fingerprint.get("units")):
        return None
    return Request(claim["outcome"].casefold(), _number(claim["value"]), claim["unit"], specimen["sample"],
                   conditions, _normalized(conditioning[1]), subject, re.sub(r"\s+", "", method[1].casefold()),
                   method[3])


def unmatched_condition(statement, fingerprint):
    explicit = _UNTESTED.fullmatch(statement.strip())
    if (not explicit or not _CLAIM.fullmatch(explicit["claim"])
            or not _SPECIMEN.fullmatch(fingerprint.get("population_or_material", ""))
            or _normalized(explicit["condition"]) != _normalized(fingerprint.get("timeframe", ""))):
        return None
    condition = explicit["condition"]
    return {
        "code": "unmatched_measurement_condition",
        "observed": f"The available review does not establish the result {condition}.",
        "action": f"Find results {condition} for the same material and specimen settings. "
                  "Compare measurements made with the same test method before revising.",
        "citations": [], "target": "result under the stated exposure and test conditions",
    }


def preferred_abstract(records, question, wanted):
    """Use an identifier discovered in the public search for the named material."""
    scope = {"subject": wanted.subject}
    if screen_draft_citation({"title": question, "quote": ""}, scope)["subject"] != "present":
        return None
    identifiers = {record["study_id"] for record in records
                   if record["origin"] == "crossref_abstract"
                   and screen_draft_citation({"title": record["title"], "quote": ""}, scope)["subject"] == "present"}
    return next(iter(identifiers)) if len(identifiers) == 1 else None


def _has_methods(text, wanted):
    pairs = re.compile(
        r"\b(?P<first>\w+) and (?P<second>\w+) specimens were conditioned at"
        r"(?P<conditioning>[^\n]{1,250})\baccording to the "
        r"(?P<standards>astm [a-z]\s*[0-9]+-[0-9]{4} standard and the astm [a-z]\s*[0-9]+-[0-9]{4} standard)"
        r" at a crosshead speed of (?P<speeds>[0-9.]+\s*mm/min and [0-9.]+\s*mm/min), respectively"
    )
    paragraphs = "\n".join(_normalized(para) for para in text.split("\n\n"))
    for match in pairs.finditer(paragraphs):
        outcomes = (match["first"], match["second"])
        standards = [re.sub(r"\s+", "", val)
                     for val in re.findall(r"astm [a-z]\s*[0-9]+-[0-9]{4}", match["standards"])]
        speeds = re.findall(r"([0-9.]+)\s*mm/min", match["speeds"])
        if wanted.conditioning in match["conditioning"] and (
                wanted.outcome.split()[0], wanted.standard, wanted.speed) in zip(outcomes, standards, speeds, strict=True):
            return True
    return False


def _matched_row(table, wanted):
    rows = table["rows"]
    if (not table.get("id") or not rows or not rows[0] or
            not all(cell["header"] for cell in rows[0]) or
            not _SAMPLE_HEADER.fullmatch(rows[0][0]["text"])):
        return None
    columns = [_HEADER.fullmatch(cell["text"]) for cell in rows[0][1:]]
    if not all(columns):
        return None
    names = [re.sub(r"(?<=[a-z])(?=strength|modulus)", " ", col["name"].casefold()).strip() for col in columns]
    metrics = [bool(re.fullmatch(_OUTCOME, name)) for name in names]
    if sum(metrics) < 2 or all(metrics) or len(set(names)) != len(names):
        return None
    matches = []
    for index, row in enumerate(rows[1:], 1):
        if len(row) != len(rows[0]) or _normalized(row[0]["text"]) != _normalized(wanted.sample):
            continue
        if any(cell["rowspan"] != "1" or cell["colspan"] != "1" or cell["text_truncated"] for cell in rows[0] + row):
            continue
        conditions = frozenset(
            _normalized(f'{cell["text"]}{"" if col["unit"] == "%" else " "}{col["unit"]} {name}')
            for col, name, cell, metric in zip(columns, names, row[1:], metrics, strict=True) if not metric
        )
        if conditions != wanted.conditions:
            continue
        outcomes = {}
        for col, name, cell, metric in zip(columns, names, row[1:], metrics, strict=True):
            if metric:
                value = _CELL.fullmatch(cell["text"])
                if not value or col["unit"] not in {"MPa", "GPa"}:
                    return None
                outcomes[name] = (value["value"], col["unit"], cell["text"])
        if wanted.outcome in outcomes and outcomes[wanted.outcome][1] == wanted.unit:
            matches.append((index, outcomes))
    return matches[0] if len(matches) == 1 else None


def _exact_prose(text, specimen, outcomes):
    sample = re.compile(rf"\b(?:sample|specimen)(?: no\.)?\s+{re.escape(specimen)}(?![a-z0-9-])", re.I)
    for excerpt in _LIST.finditer(text):
        names = [name.casefold() for name in re.findall(_OUTCOME, excerpt["head"], re.I)]
        values = re.findall(rf"({_NUMBER}) (MPa|GPa)", excerpt["values"])
        if (not sample.search(excerpt["context"]) or len(names) != len(values) or
                len(names) != len(set(names)) or set(names) != set(outcomes)):
            continue
        if all(unit == outcomes[name][1] and _number(value) == _number(outcomes[name][0])
               for name, (value, unit) in zip(names, values, strict=True)):
            if len(excerpt[0]) <= 600:
                return excerpt.span()
    return None


def recover(db, project_id, passages, wanted, *, resolved_source=None, limit=8):
    """Use one existing passage slot for a verified row, even after follow-up."""
    candidates = passages
    if resolved_source and all(p["source_id"] != resolved_source for p in passages):
        archive = db.execute("""
            SELECT s.id AS source_id,s.project_id,s.digest,s.url,s.license_status,s.created_at AS retrieved_at,
                   d.title,d.study_id,d.origin,
                   coalesce((SELECT max(sr.id) FROM source_reviews sr WHERE sr.source_id=s.id),0) AS review_version
            FROM sources s JOIN source_details d ON d.source_id=s.id
            WHERE s.project_id=? AND s.id=?
              AND coalesce((SELECT sr.status FROM source_reviews sr WHERE sr.source_id=s.id
                            ORDER BY sr.id DESC LIMIT 1),'active')='active'
        """, (project_id, resolved_source)).fetchone()
        if archive:
            candidates = [*passages, dict(archive)]
    seen = set()
    matches = []
    for passage in candidates:
        source_id = passage["source_id"]
        if (source_id in seen or passage["origin"] not in {"europepmc_fulltext", "ncbi_oai_fulltext"}
                or screen_draft_citation({"title": passage["title"], "quote": ""},
                                         {"subject": wanted.subject})["subject"] != "present"):
            continue
        seen.add(source_id)
        stored = db.execute("""SELECT s.text, d.metadata FROM sources s JOIN documents d ON d.source_id=s.id
                               WHERE s.project_id=? AND s.id=?""", (project_id, source_id)).fetchone()
        if not stored:
            continue
        text, raw = stored[0], stored[1]
        document = json.loads(raw)
        identity_checked = (document.get("identity_status") == "matched"
                            or document.get("envelope_identity") == "matched")
        if not identity_checked or document.get("tables_bounded") or not _has_methods(text, wanted):
            continue
        rows = [(table, row) for table in document.get("tables", []) if (row := _matched_row(table, wanted))]
        if len(rows) != 1:
            continue
        table, (index, outcomes) = rows[0]
        span = _exact_prose(text, wanted.sample, outcomes)
        if span is None:
            continue
        start, end = span
        result = {
            "policy": POLICY, "table_id": table["id"], "table_label": table["label"],
            "row": index, "sample": wanted.sample, "conditions": sorted(wanted.conditions),
            "test_standard": wanted.standard.upper(), "test_speed_mm_per_min": wanted.speed,
            "measurements": [{"outcome": name, "value": value, "units": unit, "cell": cell}
                             for name, (value, unit, cell) in outcomes.items()],
        }
        matches.append((passage, dict(passage, start_offset=start, end_offset=end,
                                      text=text[start:end], measurement_row=result)))
    # Competing sources are left to the ordinary review. Copies of one
    # identical table row may share the same study identifier.
    if not matches or any(p["study_id"] != matches[0][0]["study_id"]
                          or narrowed["measurement_row"] != matches[0][1]["measurement_row"]
                          for p, narrowed in matches):
        return passages
    selected, row = matches[0]
    if selected not in passages:
        return [row, *passages][:limit]
    return [row if p is selected else p for p in passages]


def rank_findings(citations, ranked):
    marked = next((c for c in citations if c.get("measurement_row", {}).get("policy") == POLICY), None)
    if marked is None:
        return ranked
    finding = {
        **{key: marked[key] for key in ("source_id", "start_offset", "end_offset")},
        "citation": marked["label"], "statement": marked["quote"], "method": POLICY,
        "measurements": [f'{m["value"]} {m["units"]}' for m in marked["measurement_row"]["measurements"]],
        "study_design": None, "context_verified": False, "status": "candidate", "limitations": [_LIMIT],
    }
    key = (finding["source_id"], finding["start_offset"], finding["end_offset"])
    others = [f for f in ranked if (f["source_id"], f["start_offset"], f["end_offset"]) != key]
    return select_findings([finding, *others], citations, diversify=False)


def outcome_check(wanted, citations):
    row = next((c for c in citations if c.get("measurement_row", {}).get("policy") == POLICY), None)
    if row is None:
        return None
    location = row["measurement_row"]
    measured = {entry["outcome"]: entry for entry in location["measurements"]}
    expected = measured[wanted.outcome]
    alternatives = [entry for entry in measured.values()
                    if entry["outcome"].endswith(" strength") and entry["outcome"] != wanted.outcome
                    and entry["units"] == wanted.unit and _number(entry["value"]) == wanted.value]
    swapped = _number(expected["value"]) != wanted.value and len(alternatives) == 1
    table = f'{location["table_label"]}, sample {location["sample"]}'
    actual = f'{expected["cell"]} {expected["units"]} for {wanted.outcome}'
    if swapped:
        other = alternatives[0]["outcome"]
        alternate = alternatives[0]
        observed = (f'{table} reports {actual} and {alternate["cell"]} {alternate["units"]} for {other}. '
                    f'The draft value matches the {other} cell. {_LIMIT}')
        action = (f"Check {table} and its methods. Review a correction to {actual}, "
                  f"or relabel the stated value as {other} if that is the intended outcome.")
    else:
        observed = f'{table} reports {actual}. {_LIMIT}'
        action = f"Open {table} and compare the units, specimen and test methods with the original draft claim."
    return {"code": "verify_reported_outcome" if swapped else "verify_measurement_row", "observed": observed,
            "action": action, "citations": [row["label"]], "target": "measured outcome for the cited specimen"}
