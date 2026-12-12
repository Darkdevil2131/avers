"""Bounded measurement checks for quote review, never a scientific verdict."""
import re

from .text_spans import sentence_spans

_DEVICE = re.compile(r"\b(iphone|smartphone|pedometer|accelerometer|fitbit|smartwatch)s?\b", re.I)
_DAILY = re.compile(r"\bsteps? (?:per day|a day)\b|\bsteps?/day\b", re.I)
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


def screening_hold(question, sentence):
    if paired_request(question):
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


def body_comparison(question, text, locations):
    """Only a unique full sentence inside a marked JATS body paragraph is eligible."""
    matches = []
    for loc in locations:
        if loc.get('section') != 'body' or loc.get('kind') != 'p':
            continue
        start = loc['start']
        for a, b in sentence_spans(text[start:loc['end']]):
            quote = text[start+a:start+b]
            if 30 <= len(quote) <= 600 and quote.endswith('.') and paired_result(question, quote):
                matches.append((start+a, start+b))
                if len(matches) > 1:
                    return None
    return matches[0] if matches else None
