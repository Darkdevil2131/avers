"""Dependency-free timepoint matching shared by the optional model and offline replay."""
from decimal import Decimal
import re

_UNIT = r'(?:hour|day|week|month|year)s?'
_NUMBER = r'\d+(?:\.\d+)?'
_TIME = re.compile(
    rf'\b(?:({_NUMBER})(?:\s+|\s*[-‐‑]\s*)({_UNIT})|({_UNIT})\s+({_NUMBER}))\b', re.I)
_AMBIGUOUS_LEFT = re.compile(
    r'(?:\d\s*(?:[,/–—-]|and|or|to)|\b(?:before|within|approximately|about|than)|[<>≤≥±])\s*$',
    re.I)
_AMBIGUOUS_RIGHT = re.compile(r'^\s*(?:[,/–—-]|and|or|to)\s*\d', re.I)


def _timepoints(text):
    """Recognize simple explicit times. Never infer equivalence or resolve a range."""
    points = set()
    for match in _TIME.finditer(text):
        number, unit, leading_unit, trailing_number = match.groups()
        if (_AMBIGUOUS_LEFT.search(text[:match.start()])
                or _AMBIGUOUS_RIGHT.search(text[match.end():])):
            return None
        points.add((Decimal(number or trailing_number), (unit or leading_unit).lower().rstrip('s')))
    return points
