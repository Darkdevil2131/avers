"""Conservative within-study check of explicitly paired veneer measurements."""
from decimal import Decimal
import re

from .text_spans import sentence_spans

POLICY = "veneer-measurement-pair-v1"
_VALUE = r"[0-9]{1,4}(?:\.[0-9]{1,5})?"
_CLAIM = re.compile(
    rf"optimized (?:recycled )?pet masonry veneers? (?:had|has|have) (?:a )?"
    rf"(?P<kind>four[- ]point flexural|flexural|compressive|compression) strength of "
    rf"(?P<value>{_VALUE}) mpa\.?$", re.I,
)
_FORMULATION = re.compile(
    r"^the (?:globally )?optimized formulation contained\b.{0,380}\bpet\b"
    r".{0,220}\bmasonry veneers?\.$", re.I,
)
_PAIRED = re.compile(
    rf"^the flexural strength \(four[- ]point\) was (?P<flexural>{_VALUE}) mpa, "
    rf"and the compress(?:ive|ion) strength was (?P<compression>{_VALUE}) mpa"
    r"(?:\.|; these values show [^.!?]{1,180}\.)$", re.I,
)


def scope(question):
    return _CLAIM.fullmatch(question.strip())


def paired_span(text):
    """Keep only adjacent, same-paragraph formulation and measurement sentences."""
    prior = match = None
    for left, right in sentence_spans(text):
        pair = _PAIRED.fullmatch(text[left:right])
        if pair and prior is not None and not re.search(r"\n\s*\n", text[prior[1]:left]):
            if _FORMULATION.fullmatch(text[prior[0]:prior[1]]):
                if match is not None:
                    return None
                match = prior[0], right, pair
        prior = left, right
    return match


def mismatch(question, citations):
    claim = scope(question)
    if not claim:
        return None
    kind = "flexural" if "flexural" in claim["kind"].casefold() else "compression"
    other = "compression" if kind == "flexural" else "flexural"
    pairs = []
    for citation in citations:
        if not citation.get("veneer_measurement_pair"):
            continue
        span = paired_span(citation["quote"])
        if span:
            pairs.append((citation["label"], span[2]))
    # Do not select between multiple inconsistent or independent observations.
    if len(pairs) != 1:
        return None
    label, result = pairs[0]
    if (Decimal(claim["value"]) != Decimal(result[other])
            or Decimal(result[kind]) == Decimal(result[other])):
        return None
    return {
        "code": "verify_reported_outcome",
        "observed": (f"Within the cited formulation, {result['flexural']} MPa is four-point "
                     f"flexural strength and {result['compression']} MPa is compressive strength."),
        "action": "Check whether the draft swapped the two measurements. Verify the formulation and methods before revising.",
        "citations": [label],
        "target": "outcome associated with the reported measurement",
    }
