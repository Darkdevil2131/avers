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


def scoped(question, context):
    values = {key: normalized(context.get(key, "")) for key in (
        "subject", "measurement", "study_design", "population_or_material", "conditions",
    )}
    question = normalized(question)
    return (
        values["subject"] in {"iphone", "iphones"}
        and values["measurement"] in {"step count", "step counts"}
        and values["study_design"] == "cross sectional"
        and values["population_or_material"] in {"adults", "healthy adults"}
        and values["conditions"] == "free living"
        and _DEVICES.search(question) is not None
        and all(re.search(r"\b" + phrase + r"\b", question)
                for phrase in ("pedometer", "free living", "mean", "step counts?"))
        and set(question.split()) <= _PROTOCOL_TERMS
    )



def retrieval_query():
    """Reframe only this known measurement protocol, without study IDs or answers."""
    return "iPhone versus pedometer mean step count steps per day results"
