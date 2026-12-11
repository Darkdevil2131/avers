"""Recover original paired daily step-count results for a scoped adult draft."""
import re

from .space_review import normalized

POLICY = "adult-device-step-comparison-v1"
_DEVICES = re.compile(r"\biphone(?:s)?\b")
_PROTOCOL_TERMS = frozenset("""
    a adult adults against and are between compare compared comparison count counts daily data day
    device devices did difference do does for free healthy how iphone iphones in is living
    mean measure measured measuring of per pedometer reported result results step steps study
    than the to use used using validation versus vs was were what when which with
""".split())


def _protocol_matches(context):
    values = {key: normalized(context.get(key, "")) for key in (
        "subject", "measurement", "study_design", "population_or_material", "conditions",
    )}
    return (
        values["subject"] in {"iphone", "iphones"}
        and values["measurement"] in {"step count", "step counts"}
        and values["study_design"] == "cross sectional"
        and values["population_or_material"] in {"adults", "healthy adults"}
        and values["conditions"] == "free living"
    )


def scoped(question, context):
    question = normalized(question)
    return (
        _protocol_matches(context)
        and _DEVICES.search(question) is not None
        and all(re.search(r"\b" + phrase + r"\b", question)
                for phrase in ("pedometer", "free living", "mean", "step counts?"))
        and set(question.split()) <= _PROTOCOL_TERMS
    )


# A batch carries the approved method/population in the saved fingerprint,
# not necessarily in its verbatim question. Only accept unqualified observed
# daily mean comparisons here; don't discard duration, context or qualifiers.
_MEAN = r"mean (?:daily )?step counts?"
_DRAFT_COMPARISON = re.compile(
    rf"(?:the iphone measured (?:an? )?(?:higher|lower) {_MEAN} than (?:the )?pedometer"
    rf"|(?:the )?{_MEAN} was (?:higher|lower) with (?:the )?iphone than with (?:the )?pedometer"
    rf"|(?:the )?{_MEAN} measured using (?:the )?iphone was (?:higher|lower)"
    r" than that measured using (?:the )?pedometer)"
)


def scoped_draft_statement(question, draft_quote, context):
    if question != draft_quote or not _protocol_matches(context):
        return False
    # Fingerprint fields not required in the core protocol may still narrow it.
    if any(normalized(context.get(field, "")) not in allowed for field, allowed in (
        ("variable", {"", "step count", "step counts"}),
        ("outcome", {"", "step count", "step counts", "physical activity"}),
        ("units", {"", "steps per day", "steps day"}),
        ("timeframe", {"", "daily", "per day"}),
    )):
        return False
    # Only formatting punctuation is ignored, not signs, ratios or operators.
    return bool(re.fullmatch(r"[A-Za-z .]+", question)
                and _DRAFT_COMPARISON.fullmatch(normalized(question)))


_POPULATION = re.compile(r"\b(?:child(?:ren)?|pediatric|paediatric|adolescents?|teenagers?|minors?)\b")


def needs_population_review(statement, context):
    claim = normalized(statement)
    # This device comparison's validated development scope is adults only.
    return (all(re.search(r"\b" + term + r"\b", claim)
                for term in ("iphones?", "pedometers?", "step counts?"))
            and bool(_POPULATION.search(claim) or
                     _POPULATION.search(normalized(context.get("population_or_material", "")))))


def retrieval_query():
    """Reframe only this known measurement protocol, without study IDs or answers."""
    return "iPhone versus pedometer mean step count steps per day results"
