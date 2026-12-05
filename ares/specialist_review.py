"""Bounded specialist routing and a separate provenance challenge.

Read-only candidate assessments. No scientific direction, clinical guidance,
or proof of independence is inferred from this policy.
"""
import re
from collections import Counter

from . import space_review
from .observation_provenance import compare_observation_pointers
from .study_identifiers import evidence_identity

POLICY = "bounded-domain-context-v1"
CRITIC_POLICY = "independent-provenance-challenge-v1"
_ARCHIVES = {"europepmc_fulltext", "ncbi_oai_fulltext", "ncbi_bioc_fulltext"}
_MATERIAL = re.compile(r"\b(concrete|mortar|polymer|cement|pervious|asphalt)\b")
_OBSERVATIONAL = re.compile(r"\b(observational|cross sectional|survey|cohort)\b")
_BENIGN_HEALTH = re.compile(r"\b(sleep quality|physical activity|health related quality of life)\b")


def _contains(text, value):
    token = space_review.normalized(value or "")
    return bool(token) and f" {token} " in f" {space_review.normalized(text)} "


def choose(context):
    subject = space_review.normalized(context.get("subject", ""))
    if space_review.recognized_object(subject):
        return "space"
    if _MATERIAL.search(subject):
        return "technology_materials"
    outcome = space_review.normalized(context.get("outcome", "") or context.get("variable", ""))
    design = space_review.normalized(context.get("study_design", ""))
    if _BENIGN_HEALTH.search(outcome) and _OBSERVATIONAL.search(design):
        return "medicine_observational"
    return None


def inspect(domain, citations, context, findings):
    by_label = {c["label"]: c for c in citations}
    records = []
    for finding in findings[:8]:
        citation = by_label[finding["citation"]]
        quote = finding["statement"]
        if domain == "space":
            checks = space_review.examine({"quote": quote}, context)
        elif domain == "technology_materials":
            checks = {
                field: "reported" if _contains(quote, context.get(field, "")) else "unknown"
                for field in ("subject", "outcome", "measurement", "conditions", "timeframe")
            }
            if checks["outcome"] == "unknown" and _contains(quote, context.get("variable", "")):
                checks["outcome"] = "reported"
            # Native table bindings have already validated the archive, matching
            # formulation and exact age/cell. Do not generalize these to other
            # candidates or silently substitute for the requested method.
            table = citation.get("curing_table")
            if table and finding.get("method") == table.get("policy") and table.get("archive_sha256"):
                checks["conditions"] = "reported"
                checks["timeframe"] = "reported"
                checks["outcome"] = "reported"
        elif domain == "medicine_observational":
            checks = {
                field: "reported" if _contains(quote, context.get(field, "")) else "unknown"
                for field in ("population_or_material", "outcome", "study_design", "timeframe")
            }
            if checks["outcome"] == "unknown" and _contains(quote, context.get("variable", "")):
                checks["outcome"] = "reported"
        else:
            raise ValueError("No bounded specialist for the requested domain")
        records.append({
            "citation": finding["citation"], "source_id": finding["source_id"],
            "start_offset": finding["start_offset"], "end_offset": finding["end_offset"],
            "checks": checks,
        })
    return {"policy": POLICY, "domain": domain, "candidates": records,
            "scope": "Candidate context checks only; not a scientific or clinical verdict."}


def challenge(specialist, citations, findings):
    """Independently check exact cited spans and shared evidence lineage."""
    by_label = {c["label"]: c for c in citations}
    studies = Counter(evidence_identity(c) for c in citations)
    texts = Counter(c.get("digest") for c in citations if c.get("digest"))
    shared = {label for pointer in compare_observation_pointers(citations) for label in pointer["citations"]}
    spans = {(f["citation"], f["source_id"], f["start_offset"], f["end_offset"]): f for f in findings}
    records = []
    for candidate in specialist["candidates"]:
        label, source, start, end = (candidate[k] for k in ("citation", "source_id", "start_offset", "end_offset"))
        citation = by_label.get(label)
        finding = spans.get((label, source, start, end))
        exact = bool(citation and finding and citation["source_id"] == source
                     and citation["start_offset"] <= start < end <= citation["end_offset"]
                     and citation["quote"][start - citation["start_offset"]:end - citation["start_offset"]]
                     == finding["statement"])
        blockers = []
        if not exact:
            blockers.append("unverified_candidate_span")
        if not citation or (citation.get("origin") not in _ARCHIVES
                            or not citation.get("domain_archive_verified")):
            blockers.append("primary_fulltext_not_verified")
        if citation and (label in shared or studies[evidence_identity(citation)] > 1
                         or citation.get("digest") and texts[citation["digest"]] > 1):
            blockers.append("possible_shared_evidence_lineage")
        if "different" in candidate["checks"].values():
            blockers.append("specialist_context_mismatch")
        if "unknown" in candidate["checks"].values():
            blockers.append("specialist_context_incomplete")
        blockers.append("independent_corroboration_not_established")
        records.append({"citation": label, "start_offset": start, "end_offset": end, "exact_span": exact,
                        "review_needed": blockers})
    return {"policy": CRITIC_POLICY, "candidates": records,
            "scope": "Provenance challenge only; reviewed stance and readiness are unchanged."}
