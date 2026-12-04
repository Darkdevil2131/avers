"""Evidence-bound comparison of an explicit, paired concrete curing result."""
from decimal import Decimal
from itertools import pairwise
import re
from .agents import select_findings
from .text_spans import sentence_spans

POLICY = "paired-concrete-curing-result-v1"
_NUM = r"[0-9]{1,5}(?:\.[0-9]{1,5})?"
_CLAIM = re.compile(
    rf"(?P<material>[^.!?]{{3,80}}? concrete) with (?P<dose>{_NUM}) kg/m[3³] of (?P<fiber>[^.!?]{{3,60}}? fibers?)"
    rf" had a (?P<kind>compressive|flexural) strength of (?P<value>{_NUM}) MPa at (?P<age>[0-9]{{1,3}}) days\.",
    re.I,
)
_AT_AGE = rf"(?P<early>{_NUM}) MPa at (?P<hours>[0-9]{{1,3}}) (?:curing )?(?:h|hours?) and "
_AT_AGE += rf"(?P<value>{_NUM}) MPa at (?P<days>[0-9]{{1,3}}) (?:curing )?days"
_COMP = re.compile(
    rf"In the mixture with (?P<dose>{_NUM}) kg/m[3³] of (?P<fiber>[^.!?]{{3,60}}? fibers?), "
    rf"the compressive strength was {_AT_AGE}\.", re.I,
)
_FLEX = re.compile(
    rf"The flexural strength was {_AT_AGE}(?:\.|, and the splitting tensile strength was {_NUM}"
    r" MPa at [0-9]{1,3} days of curing\.)", re.I,
)
_OPEN_ORIGINS = {"ncbi_oai_fulltext", "europepmc_fulltext", "ncbi_bioc_fulltext"}
_LIMIT = "The measurements apply to the cited fiber dose and curing age, not to a different mix or age."


def _normal(text):
    return " ".join(text.casefold().replace("³", "3").split())


def request(statement, context):
    claim = _CLAIM.fullmatch(statement.strip())
    if not claim or context.get("units") != "MPa":
        return None
    if _normal(context.get("outcome", "")) != claim["kind"].casefold() + " strength":
        return None
    if _normal(context.get("timeframe", "")) != f'{claim["age"]} days':
        return None
    conditions = _normal(context.get("conditions", ""))
    prefix = _normal(f'{claim["dose"]} kg/m3 {claim["fiber"]} in ')
    if not conditions.startswith(prefix):
        return None
    material = conditions[len(prefix):]
    if len(material) < 18 or not material.endswith(" concrete"):
        return None
    return claim, material


def annotate(citations, wanted, verified_sources):
    if not wanted:
        return citations
    claim, material = wanted
    matches, seen = {}, set()
    for citation in citations:
        source_id = citation["source_id"]
        if (citation["origin"] not in _OPEN_ORIGINS or source_id not in verified_sources
                or source_id in seen):
            continue
        seen.add(source_id)
        text = verified_sources[source_id]
        if len(text) > 250_000:
            continue
        for (left, end), (start, right) in pairwise(sentence_spans(text)):
            comp, flex = _COMP.fullmatch(text[left:end]), _FLEX.fullmatch(text[start:right])
            if (not comp or not flex or re.search(r"\n\s*\n", text[end:start])
                    or Decimal(comp["dose"]) != Decimal(claim["dose"])
                    or _normal(comp["fiber"]) != _normal(claim["fiber"])
                    or comp["days"] != flex["days"] or comp["days"] != claim["age"]
                    or comp["hours"] != flex["hours"]
                    or material not in _normal(text[:left].split("\n\n")[-1])):
                continue
            a, b = left, right
            key = (citation["source_id"], a, b)
            matches.setdefault(key, (citation, dict(citation, start_offset=a, end_offset=b,
                quote=text[left:right], text=text[left:right], curing_pair={
                    "policy": POLICY, "dose": comp["dose"], "days": comp["days"],
                    "compressive": comp["value"], "flexural": flex["value"],
                })))
    if len(matches) != 1:
        return citations
    original, marked = next(iter(matches.values()))
    return [marked if c is original else c for c in citations]


def rank_findings(citations, ranked):
    marked = next((c for c in citations if c.get("curing_pair", {}).get("policy") == POLICY), None)
    if not marked:
        return ranked
    finding = {
        **{key: marked[key] for key in ("source_id", "start_offset", "end_offset")},
        "citation": marked["label"], "statement": marked["quote"], "method": POLICY,
        "measurements": [f'{marked["curing_pair"][k]} MPa' for k in ("compressive", "flexural")],
        "study_design": None, "context_verified": False, "status": "candidate", "limitations": [_LIMIT],
    }
    rest = [f for f in ranked if f["citation"] != marked["label"]]
    return select_findings([finding, *rest], citations, diversify=False)


def outcome_check(wanted, citations):
    if not wanted:
        return None
    claim, _ = wanted
    marked = next((c for c in citations if c.get("curing_pair", {}).get("policy") == POLICY), None)
    if not marked:
        return None
    pair = marked["curing_pair"]
    kind = claim["kind"].casefold()
    other = "flexural" if kind == "compressive" else "compressive"
    if Decimal(claim["value"]) != Decimal(pair[other]) or Decimal(pair[other]) == Decimal(pair[kind]):
        return None
    return {"code": "verify_reported_outcome", "citations": [marked["label"]],
            "observed": (f'At {pair["dose"]} kg/m3 and {pair["days"]} curing days the cited mixture reports '
                         f'{pair["compressive"]} MPa compressive and {pair["flexural"]} MPa flexural strength.'),
            "action": "Check whether the draft swapped the two outcomes. Verify the mixture and methods before revising.",
            "target": "measured strength at the cited dose and curing age"}
