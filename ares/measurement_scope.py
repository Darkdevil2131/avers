"""Bounded measurement checks for quote review, never a scientific verdict."""
import re

from .text_spans import sentence_spans

_DEVICE = re.compile(r"\b(iphone|smartphone|pedometer|accelerometer|fitbit|smartwatch)s?\b", re.I)
_DAILY = re.compile(r"\bsteps? (?:per day|a day)\b|\bsteps?/day\b", re.I)
# Require a recorded numeric value attached to each daily unit, not another
# study's sample count, an SD alone, a p-value or a bare protocol description.
_MEASURED_RATE = re.compile(
    r"(?<![\w.,+−-])(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,8})(?:\.[0-9]{1,4})?"
    r"(?:[ ]*\(SD[ ]+[0-9,]+(?:\.[0-9]+)?\))?[ ]+steps?(?: (?:per day|a day)|/day)\b",
    re.I,
)
_BODY_BUDGET = 250_000
_MAX_LOCATIONS = 2_000
BODY_POLICY = "verified-paired-daily-body-review-v2"
BIOC_BODY_POLICY = "verified-paired-daily-bioc-results-v1"
# Request forms only: do not treat a bare "daily step count" phrase in a
# cited methods sentence as the two measured values required by paired_result.
_DAILY_COUNT_REQUEST = re.compile(
    r"\bdaily steps?(?: counts?)?\b|\bsteps?(?: counts?)? (?:daily|per day|a day)\b"
    r"|\bper[- ]day steps?(?: counts?)?\b", re.I
)
_AVERAGE_REQUEST = re.compile(r"\b(?:mean|average)\b", re.I)
SCREEN_POLICY = "measurement-context-v2"
_NUMBER = re.compile(r"\b\d+(?:[,.]\d+)*\b")
_INSTRUMENT = re.compile(r"\b(?:miri|nircam|nirspec|niriss|wfc3|acs|irac)(?![a-z])", re.I)
_WAVELENGTH = re.compile(r"\b(?:[µμu]m|micromet(?:er|re)s?|microns?)\b", re.I)
_MONTH = (r"January|February|March|April|May|June|July|August|September|October|November|December")
_DATE = re.compile(rf"\b(?:(\d{{1,2}}) ({_MONTH})|({_MONTH}) (\d{{1,2}})),? (\d{{4}})\b", re.I)
_COHORT = re.compile(r"\b(adult|child(?:ren)?|adolescent|infant|teenager)s?\b", re.I)
_MIX = re.compile(r"(?<![\w-])[a-z][\w-]*_\d+(?:\.\d+)?%", re.I)
_PRESSURE = re.compile(r"\b(?:Pa|kPa|MPa|GPa)\b")
_PRIOR = re.compile(r"\b(?:prior|previous|other|earlier) stud(?:y|ies)\b", re.I)


def _terms(pattern, text):
    return {token.casefold() for token in pattern.findall(text)}


def _dates(text):
    return {(int(d1 or d2), (m1 or m2).lower(), year)
            for d1, m1, m2, d2, year in _DATE.findall(text)}


def paired_request(text):
    return (len(_terms(_DEVICE, text)) == 2 and _DAILY.search(text) is not None
            and bool(re.search(r"\bmean\b", text, re.I)))


def paired_result(question, sentence):
    """Both devices, daily units and observed quantities must occur together."""
    return (_terms(_DEVICE, question) == _terms(_DEVICE, sentence)
            and len(_DAILY.findall(sentence)) >= 2 and len(_NUMBER.findall(sentence)) >= 2
            and bool(re.search(r"\bmean\b", sentence, re.I)) and not _PRIOR.search(sentence)
            and not (_terms(_COHORT, sentence) - _terms(_COHORT, question)))


def observation_request(text):
    return (len(_terms(_INSTRUMENT, text)) == 1 and _WAVELENGTH.search(text) is not None
            and len(_dates(text)) == 1)


def preferred(question, sentence):
    """Order by measurement scope without using the claimed answer value."""
    if paired_request(question):
        return paired_result(question, sentence)
    if observation_request(question):
        return (_terms(_INSTRUMENT, question) == _terms(_INSTRUMENT, sentence)
                and _dates(question) == _dates(sentence) and bool(_WAVELENGTH.search(sentence))
                and bool(re.search(r"\b(?:observed|imaged|measured|detected)\b", sentence, re.I)))
    return False


def paired_screen_request(question):
    """Recognize equivalent daily mean comparison wording for screening only.

    Keep paired_request and the versioned selector unchanged for replay.
    """
    return (len(_terms(_DEVICE, question)) == 2 and bool(_AVERAGE_REQUEST.search(question))
            and bool(_DAILY.search(question) or _DAILY_COUNT_REQUEST.search(question)))


def screening_hold(question, sentence):
    if paired_screen_request(question):
        if not paired_result(question, sentence):
            return 'paired_measurement_review_required'
        if _terms(_COHORT, question) != _terms(_COHORT, sentence):
            return 'cohort_review_required'
    if _terms(_INSTRUMENT, question) and _WAVELENGTH.search(question):
        if (_terms(_INSTRUMENT, question) != _terms(_INSTRUMENT, sentence)
                or not _WAVELENGTH.search(sentence) or _dates(question) != _dates(sentence)):
            return 'observation_review_required'
    if _MIX.search(question) and _PRESSURE.search(question):
        if (len(_terms(_MIX, question)) != 1 or _terms(_MIX, question) != _terms(_MIX, sentence)
                or set(_PRESSURE.findall(question)) != set(_PRESSURE.findall(sentence))):
            return 'material_review_required'
    return None


def body_comparison(question, text, locations, *, policy=BODY_POLICY):
    """Find a unique scoped measurement in a marked paragraph of a verified archive."""
    section, kind = {
        BODY_POLICY: ('body', 'p'),
        BIOC_BODY_POLICY: ('RESULTS', 'paragraph'),
    }[policy]
    if (not paired_screen_request(question) or not isinstance(locations, list)
            or len(locations) > _MAX_LOCATIONS or len(text) > _BODY_BUDGET):
        return None
    matches = set()
    scanned = 0
    for loc in locations:
        if not isinstance(loc, dict) or loc.get('section') != section or loc.get('kind') != kind:
            continue
        start, end = loc.get('start'), loc.get('end')
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
            return None
        scanned += end - start
        if scanned > _BODY_BUDGET:
            return None
        for a, b in sentence_spans(text[start:end]):
            quote = text[start+a:start+b]
            if (30 <= len(quote) <= 600 and quote.endswith('.') and paired_result(question, quote)
                    and len(_MEASURED_RATE.findall(quote)) == 2
                    and not (_terms(_COHORT, question) - {"adult"} - _terms(_COHORT, quote))):
                matches.add((start+a, start+b))
                if len(matches) > 1:
                    return None
    return next(iter(matches), None)
