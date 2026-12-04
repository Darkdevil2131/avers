"""Bounded Space observation context and separate reviewed-evidence decisions."""
import re
import unicodedata
from collections import Counter
from typing import Literal, TypedDict

from .observation_provenance import compare_observation_pointers
from .study_identifiers import evidence_identity

FINDING_POLICY = "space-observation-context-v1"

Status = Literal["reported", "different", "unknown"]
Independence = Literal["shared_publisher_pointer", "unknown"]
_INDEPENDENCE_NOTES = {
    "shared_publisher_pointer": "Publisher pointers share a JWST programme and observation number. Check the visit, exposure IDs, and instrument in MAST.",
    "unknown": "Observation independence is unverified. Check the visit, exposure IDs, and instrument in the observing archive.",
}
_OBJECT = re.compile(r"\b(?:wasp\s+\d+[a-z]|trappist\s+\d+\s*[a-z]|toi\s+\d+(?:\s+[a-z])?)\b")
_INSTRUMENTS = {
    "miri": ("miri", "mid infrared instrument"),
    "nirspec": ("nirspec", "near infrared spectrograph"),
    "niriss": ("niriss",),
}
_QUANTITIES = {
    "so2": ("so2", "sulfur dioxide", "sulphur dioxide"),
    "co2": ("co2", "carbon dioxide"),
    "ch4": ("ch4", "methane"),
    "thermal emission": ("thermal emission",),
}


class ObservationContext(TypedDict):
    object: Status
    quantity: Status
    instrument: Status
    method: Status
    conditions: Status


class CriticDecision(TypedDict):
    citation: str
    study: str
    reused_study: bool
    decision: str
    reason: str
    observation_independence: Independence
    observation_independence_note: str


def normalized(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def recognized_object(subject: str) -> bool:
    return _OBJECT.fullmatch(normalized(subject)) is not None


def _has(text: str, term: str) -> bool:
    return bool(term) and f" {term} " in f" {text} "


def _matches(text: str, expected: str) -> Status:
    return "reported" if _has(text, expected) else "unknown"


def _family(expected: str, text: str, family: dict[str, tuple[str, ...]]) -> Status:
    wanted = {key for key, tokens in family.items() if any(_has(expected, token) for token in tokens)}
    seen = {key for key, tokens in family.items() if any(_has(text, token) for token in tokens)}
    if wanted & seen:
        return "reported"
    return "different" if wanted and seen else _matches(text, expected)


def examine(citation: dict, context: dict) -> ObservationContext:
    """Check observable context; the presence of a term carries no evidence direction."""
    text = normalized(citation["quote"])
    subject = normalized(context.get("subject", ""))
    objects = set(_OBJECT.findall(text))
    object_match = _matches(text, subject)
    if object_match == "unknown" and objects:
        object_match = "different"
    method = normalized(context.get("study_design", ""))
    conditions = normalized(context.get("conditions", ""))
    method_families = {
        "transmission": ("transmission spectrum", "transmission spectroscopy"),
        "eclipse": ("secondary eclipse", "occultation"),
    }
    return {
        "object": object_match,
        "quantity": _family(normalized(context.get("variable", "")), text, _QUANTITIES),
        "instrument": _family(normalized(context.get("measurement", "")), text, _INSTRUMENTS),
        "method": _family(method, text, method_families),
        "conditions": _matches(text, conditions),
    }


def can_rank_observations(context: dict) -> bool:
    return recognized_object(context.get("subject", "")) and all(
        context.get(field) for field in ("variable", "measurement", "study_design")
    )


def rank_observation_findings(citations: list[dict], question: str, ranked: list[dict], context: dict) -> list[dict]:
    from .agents import finding_candidates, select_findings

    candidates = finding_candidates(citations, question)
    return select_findings(prioritize_observations(candidates, ranked, context), citations, diversify=False)


def prioritize_observations(candidates: list[dict], ranked: list[dict], context: dict) -> list[dict]:
    """Prefer complete, contextual observation sentences within the existing review cap."""
    selected = []
    seen = set()
    for candidate in candidates:
        statement = candidate["statement"]
        if not statement.endswith("."):
            continue
        observation = examine({"quote": statement}, context)
        if not all(observation[field] == "reported" for field in ("object", "quantity", "instrument", "method")):
            continue
        if not re.search(r"\b(?:detect\w*|measur\w*|observ\w*|report\w*|found|shows?)\b", statement, re.I):
            continue
        key = (candidate["source_id"], candidate["start_offset"])
        selected.append({**candidate, "method": FINDING_POLICY})
        seen.add(key)
        if len(selected) == 3:
            return selected
    selected.extend(candidate for candidate in ranked
                    if (candidate["source_id"], candidate["start_offset"]) not in seen)
    return selected[:3]


def review(citations: list[dict], reviewed_claim: dict | None) -> list[CriticDecision]:
    """Check exact reviewed links independently of the specialist's recognition."""
    studies = Counter(evidence_identity(c) for c in citations)
    shared = {label for pointer in compare_observation_pointers(citations) for label in pointer["citations"]}
    shared_sources = {c["source_id"] for c in citations if c["label"] in shared}
    decisions = []
    for citation in citations:
        observation = citation["space_observation"]
        study = evidence_identity(citation)
        matches = [
            link for link in (reviewed_claim or {}).get("evidence", [])
            if link["source_id"] == citation["source_id"] and not link["exclusions"]
            and citation["start_offset"] <= link["start_offset"] < link["end_offset"] <= citation["end_offset"]
        ]
        directions = {link["stance"] for link in matches}
        if "different" in observation.values():
            decision, reason = "context_mismatch", "The passage names a different observation context."
        elif directions == {"contradicts"}:
            decision, reason = "reviewed_opposition", "A reviewer recorded direct opposition on this exact span."
        elif directions == {"supports"}:
            decision, reason = "reviewed_support", "A reviewer recorded direct support on this exact span."
        elif len(directions) > 1:
            decision, reason = "conflicting_reviews", "Reviewed directions disagree within this passage."
        else:
            missing = [field for field, status in observation.items() if status == "unknown"]
            decision = "insufficient_evidence"
            reason = ("Confirm " + ", ".join(missing) + " in the observation record and check the exact reported result."
                      if missing else "Review the reported result and its uncertainty before assigning direction.")
        independence: Independence = "shared_publisher_pointer" if citation["source_id"] in shared_sources else "unknown"
        decisions.append({"citation": citation["label"], "study": study, "reused_study": studies[study] > 1,
                          "decision": decision, "reason": reason,
                          "observation_independence": independence,
                          "observation_independence_note": _INDEPENDENCE_NOTES[independence]})
    return decisions



def needed_observation(context: dict) -> dict:
    subject = context["subject"]
    quantity = context.get("variable") or "the claimed quantity"
    instrument = context.get("measurement") or "an instrument with comparable sensitivity"
    method = context.get("study_design") or "a comparable observing method"
    conditions = context.get("conditions", "")
    if re.search(r"\b(?:successive|repeat|repeated)\b", conditions, re.I):
        action = (f"Compare {quantity} across {conditions} of {subject} using {instrument} and {method}. "
                  "Use a consistent reduction and report the difference with its measurement uncertainty.")
    else:
        condition_text = f" under {conditions}" if conditions else ""
        action = (f"Find a {quantity} observation of {subject} using {instrument} and {method}{condition_text}. "
                  "Check the reported measurement and uncertainty in the paper or observing archive.")
    return {"code": "space_observation_needed", "observed": "No reviewed direction is established.",
            "action": action, "citations": [], "target": "comparable observation"}
