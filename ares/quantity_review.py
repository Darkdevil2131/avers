"""Literal, review-only comparisons. Do not turn arithmetic into a stance."""
from decimal import Decimal
import re

from . import measurement_scope as scope
from .claim_review import _timepoints

POLICY = 'body-quantity-review-v1'
NUMBER = r'[0-9]{1,9}(?:\.[0-9]{1,6})?'
AMBIGUOUS = re.compile(
    r'\b(?:no|not|never|except|excluding|prior|previous|predicted|simulated|estimated|'
    r'about|approximately|between|either|or|hypothetical|expected|respectively)\b|[<>≤≥≈±?]', re.I)
FILTERS = re.compile(rf'\(({NUMBER}) and ({NUMBER}) [µμu]m\)', re.I)
MICRONS = re.compile(r'\b(?:[µμu]m|micromet(?:er|re)s?)\b', re.I)
STRENGTH = re.compile(rf'(?<![\w.,+−-])({NUMBER}) (MPa|GPa|kPa|Pa)\b')
AGE = re.compile(r'\b([1-9][0-9]{0,4}) days?\b', re.I)


def _rates(claim, quote):
    if (not scope.paired_screen_request(claim) or not scope.paired_result(claim, quote)
            or (scope._terms(scope._COHORT, claim) - {'adult'} - scope._terms(scope._COHORT, quote))):
        return None
    devices = list(scope._DEVICE.finditer(quote))
    rates = list(scope._MEASURED_RATE.finditer(quote))
    if len(rates) != 2 or len(devices) != 2:
        return None
    pairs = []
    for device, rate in zip(devices, rates):
        # A device immediately precedes its reading. Do not associate
        # ordered lists, SDs, sample sizes or an intervening comparison.
        if device.end() > rate.start() or not re.fullmatch(
                r'(?: was| recorded| measured|,|:)? ', quote[device.end():rate.start()], re.I):
            return None
        pairs.append((device[1], rate[0].split()[0]))
    if rates[0].end() >= devices[1].start():
        return None
    delta = Decimal(pairs[0][1].replace(',', '')) - Decimal(pairs[1][1].replace(',', ''))
    return ('daily_means',
            f'{pairs[0][0]} minus {pairs[1][0]} = {pairs[0][1]} − {pairs[1][1]} = {delta} steps/day.',
            'Verify the cohort, wear window and pairing before interpreting the difference. '
            'A difference of means does not establish individual agreement.')


def _filters(claim, quote):
    if not scope.observation_request(claim) or not scope.preferred(claim, quote):
        return None
    target = re.search(r'\bobserved ([\w.+−-]+(?: [\w.+−-]+){0,5}) with\b', quote, re.I)
    pairs = FILTERS.findall(quote)
    if (not target or not re.search(r'(?<![\w-])' + re.escape(target[1]) + r'(?![\w-])', claim, re.I)
            or len(pairs) != 1 or len(MICRONS.findall(quote)) != 1
            or not all(re.search(r'\bfilters?\b', t, re.I) for t in (claim, quote))
            or not re.search(r'\bfilters? \(', quote, re.I)):
        return None
    low, high = sorted(pairs[0], key=Decimal)
    if Decimal(low) <= 0 or Decimal(low) == Decimal(high):
        return None
    return ('filter_pair', f'{target[1]} filter wavelengths in ascending order are {low} and {high} µm. '
            f'The longer wavelength is {high} µm.',
            'Check the observation ID, filter names and date. Wavelengths alone cannot establish a flux change.')


def _strength(claim, quote):
    if not all(re.search(r'\bcompressive strength\b', t, re.I) for t in (claim, quote)):
        return None
    mixes = scope._MIX.findall(claim)
    ages = AGE.findall(claim)
    wanted = STRENGTH.findall(claim)
    if not (len(mixes) == len(ages) == len(wanted) == 1):
        return None
    if (_timepoints(claim) != {(Decimal(ages[0]), 'day')}
            or re.search(r'\d\s*(?:to|and|–|—|-)\s*\d', claim, re.I)
            or len(scope._PRESSURE.findall(claim)) != 1):
        return None
    # Bind only explicit parenthesized value-for-arm pairs within a
    # single dated clause. Never carry an age over a clause boundary.
    spans = list(re.finditer(r'\bat ([1-9][0-9]{0,4}) days?\b((?:(?!\bat \d)[^;()]){0,120})\(([^()]{1,220})\)', quote, re.I))
    if len(spans) != 1 or len(STRENGTH.findall(quote)) != 2:
        return None
    span, = spans
    if (span[1] != ages[0] or 'compressive strength' not in span[2].lower()
            or len(AGE.findall(quote[span.start():])) != 1
            or re.search(r'\b(?:from|through|until|before|within|after)\b|[–—]', span[2], re.I)
            or re.search(r'\b(?:and|to|from)\s*$', quote[:span.start()], re.I)):
        return None
    arms = re.split(r' and ', span[3])
    if len(arms) != 2 or AGE.search(span[3]):
        return None
    values = {}
    for arm in arms:
        measure = STRENGTH.match(arm)
        labels = scope._MIX.findall(arm)
        if (not measure or len(labels) != 1 or labels[0] in values or measure[2] != wanted[0][1]
                or not arm.endswith(labels[0])
                or not re.fullmatch(r' for (?:[a-zA-Z-]+ ){0,8}', arm[measure.end():-len(labels[0])])):
            return None
        values[labels[0]] = measure[1]
    if mixes[0] not in values:
        return None
    observed = values[mixes[0]]
    stated, unit = wanted[0]
    return ('arm_at_age', f'{mixes[0]} at {ages[0]} days. Observed minus claimed = '
            f'{observed} − {stated} = {Decimal(observed) - Decimal(stated)} {unit}.',
            'Check the original table row, age column, curing protocol and uncertainty before revising.')


def review_steps(report):
    """Bind each calculation to one verified body span, without pooling studies."""
    claim = (report.get('reviewed_claim') or {}).get('statement', '')
    if not claim or len(claim) > 1200 or AMBIGUOUS.search(claim):
        return []
    by_label = {c['label']: c for c in report['citations']}
    leads = (report.get('retrieval') or {}).get('paired_body_results', [])
    rows = []
    seen = set()
    for item in [*leads, *report['findings']]:
        label = item.get('citation')
        c = by_label.get(label)
        if not c or c.get('quote_truncated') or c['source_id'] != item.get('source_id'):
            continue
        trace = c.get('source_trace') or {}
        if (not trace.get('original_verified') or trace.get('format') != 'xml'
                or not trace.get('archive_sha256') or c.get('exclusions')):
            continue
        a, b = item['start_offset'], item['end_offset']
        if 'statement' in item:
            quote = item['statement']
            if (not any(x <= a < b <= y for x, y in c.get('body_paragraphs', []))
                    or not c['start_offset'] <= a < b <= c['end_offset']
                    or c['quote'][a-c['start_offset']:b-c['start_offset']] != quote):
                continue
            checks = (_filters, _strength)
        else:
            if (item.get('policy') != scope.BODY_POLICY or item.get('digest') != c.get('digest')
                    or item.get('archive_sha256') != trace['archive_sha256']):
                continue
            quote = item['quote']
            checks = (_rates,)
        key = (trace['archive_sha256'], a, b)
        if (key in seen or not 0 < b-a == len(quote) <= 600
                or AMBIGUOUS.search(re.sub(r'\b[Pp]\s*[<>]\s*0?\.\d+\b', '', quote))
                or any(x < b and a < y for x, y in c.get('abstract_ranges', []))):
            continue
        for check in checks:
            result = check(claim, quote)
            if result:
                kind, arithmetic, action = result
                seen.add(key)
                rows.append(dict(code=POLICY, kind=kind, citations=[label], source_id=c['source_id'],
                                 archive_sha256=key[0], digest=c['digest'], start_offset=a, end_offset=b,
                                 quote=quote, observed=f'Quantity check [{a}, {b}). {arithmetic}', action=action))
                break
    return rows
