"""Exact, condition-matched compression results for a narrow draft query."""
import re

from .text_spans import sentence_spans

POLICY = "compression-result-context-v1"
TREND_POLICY = "compression-dose-trend-v1"
ORIGINS = {"ncbi_oai_fulltext", "ncbi_bioc_fulltext", "europepmc_fulltext"}
_COMPRESSIVE = re.compile(r"\bcompressive strength\b", re.I)
_DOSE = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s*%\s*PET replacement\b", re.I)
_PERCENT = re.compile(r"\d(?:\.\d+)?\s*%")
_MEASURED = re.compile(r"\b(?:was|were|achieved|measured|recorded)\b", re.I)
_PROSPECTIVE = re.compile(r"\b(?:expected|simulated|predicted|would|target)\b", re.I)
_AGE = re.compile(r"\bafter (\d{1,3}) days?\b", re.I)
_COARSE = re.compile(r"\bcoarse aggregates?\b", re.I)
_PET = re.compile(r"\b(?:PET|polyethylene terephthalate)\b", re.I)
_CONCRETE = re.compile(r"\bconcrete\b", re.I)
_SHREDDED = re.compile(r"\bshredded\b", re.I)
_TREND_INTENT = re.compile(r"\b(?:trend|replacement effect|effect|increases?|decreases?|across doses)\b", re.I)
_TIME_OR_DOSE = re.compile(
    r"\d|%|\b(?:percent|days?|weeks?|months?|years?|age|cured?|curing|after|before|"
    r"remain(?:s|ed)?|long[- ]term|early[- ]age|later|over time)\b", re.I)
_TREND = re.compile(
    r"^The compressive strength results (?:show|showed|indicate|indicated) "
    r"(?:a clear |an? )(?:decrease|increase) in (?:compressive )?strength "
    r"as the percentage of PET replacement (?:increases|increased)\.$", re.I)



def eligible_source(source):
    return source["origin"] in ORIGINS and bool(_COARSE.search(source["title"]))


def material_query(question):
    if all(term.search(question) for term in (_PET, _COARSE, _COMPRESSIVE, _CONCRETE)):
        return '"PET" AND "coarse aggregate" AND "compressive strength" AND concrete'


def preferred_abstract(records, question):
    """Pick at most one discovered publisher record to check for a PMC copy."""
    if not (scope(question) and material_query(question)):
        return None
    return next((record["study_id"] for record in records
                 if record["origin"] == "crossref_abstract"
                 and all(term.search(record["title"]) for term in (_PET, _COARSE, _CONCRETE))
                 and _COMPRESSIVE.search(record["text"])), None)


def scope(question):
    doses, ages = _DOSE.findall(question), _AGE.findall(question)
    if not (_COMPRESSIVE.search(question) and _COARSE.search(question) and len(doses) == len(ages) == len(_PERCENT.findall(question)) == 1):
        return None
    return doses[0], ages[0]


def matching_span(text, context):
    dose, age = context
    result = re.compile(rf"\d+(?:\.\d+)?\s*(?:\(\s*±\s*\d+(?:\.\d+)?\s*\)\s*)?"
                        rf"\bMPa\s+after\s+{age}\s+days?\b", re.I)
    for left, right in sentence_spans(text):
        sentence = text[left:right]
        if (30 <= len(sentence) <= 600 and sentence.endswith(".") and
                _DOSE.findall(sentence) == [dose] and len(_PERCENT.findall(sentence)) == 1
                and _COMPRESSIVE.search(sentence) and _MEASURED.search(sentence)
                and not _PROSPECTIVE.search(sentence) and result.search(sentence)):
            return left, right


def rank_findings(citations, question, ranked):
    from .agents import finding_candidates, select_findings

    context = scope(question)
    by_label = {c["label"]: c for c in citations}
    chosen = next((f for f in finding_candidates(citations, question)
                   if eligible_source(by_label[f["citation"]])
                   and matching_span(f["statement"], context)), None)
    if chosen is None:
        return ranked
    key = chosen["source_id"], chosen["start_offset"], chosen["end_offset"]
    remaining = [f for f in ranked if (f["source_id"], f["start_offset"], f["end_offset"]) != key]
    return select_findings([{**chosen, "method": POLICY}, *remaining], citations, diversify=False)


def trend_scope(question):
    """Only a generic shredded-coarse-PET dose trend, never a timed comparison."""
    return bool(material_query(question) and _SHREDDED.search(question)
                and _TREND_INTENT.search(question) and not _TIME_OR_DOSE.search(question))


def eligible_trend_source(source):
    # The directional sentence itself need not repeat the concrete formulation.
    # Require the narrow formulation in the licensed article title instead.
    return eligible_source(source) and all(term.search(source["title"])
                                           for term in (_SHREDDED, _PET, _CONCRETE))


def matching_trend_span(text):
    """Locate a complete, expressly reported directional result; no inference."""
    for left, right in sentence_spans(text):
        if _TREND.fullmatch(text[left:right]):
            return left, right
    return None


def rank_trend_findings(citations, question, ranked):
    from .agents import finding_candidates, select_findings

    if not trend_scope(question):
        return ranked
    eligible = [c for c in citations if eligible_trend_source(c) and matching_trend_span(c["quote"])]
    chosen = next((f for f in finding_candidates(eligible, question)
                   if matching_trend_span(f["statement"]) == (0, len(f["statement"]))), None)
    if chosen is None:
        return ranked
    key = chosen["source_id"], chosen["start_offset"], chosen["end_offset"]
    remaining = [f for f in ranked if (f["source_id"], f["start_offset"], f["end_offset"]) != key]
    return select_findings([{**chosen, "method": TREND_POLICY}, *remaining], citations, diversify=False)
