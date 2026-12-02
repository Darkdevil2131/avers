"""Conservative comparison of explicit outcome clauses in different source findings."""
import re

POLICY = 'outcome-clauses-v1'
CHANGE = re.compile(r'\b(increase[sd]?|improve[sd]?|rise[sn]?|rose|grew|decrease[sd]?|'
                    r'decline[sd]?|drop(?:s|ped)?|fell|fall[sn]?)\b', re.I)
UP = re.compile(r'increas|improv|ris|rose|grew', re.I)
NEGATION = re.compile(r"\b(?:did not|does not|do not|failed to|never|no|not|without)\b|n['’]t\b", re.I)
NOUN = re.compile(r'[a-z]+(?:[- ][a-z]+){0,5}', re.I)
GOAL = re.compile(r'\b(?:may|might|could|would|should|will|if|whether|hypothesis|expected)\b', re.I)


def clause(text):
    """Recognize one subject with one intransitive change verb. Leave complex prose unresolved."""
    value = text.strip().rstrip('.').casefold()
    if GOAL.search(value):
        return None
    value = re.split(r'\b(?:reported|found|showed|observed) that\s+', value)[-1]
    condition = ''
    if value.startswith(('when ', 'as ')):
        condition, comma, value = value.partition(',')
        if not comma:
            return None
    elif value.startswith(('in ', 'during ', 'after ')) and ',' in value:
        _, value = value.split(',', 1)
    parts = re.split(r'\s+(?:when|as)\s+', value.strip(), maxsplit=1)
    if len(parts) == 2:
        if condition:
            return None
        value, condition = parts
    changes = list(CHANGE.finditer(value))
    if len(changes) != 1:
        return None
    change = changes[0]
    tail = value[change.end():].strip()
    if tail and not re.match(r'^(?:by|with|at|under|after|during|from|to|in|over)\b', tail):
        return None
    if re.search(r'[;,]|\b(?:and|but|whereas|or|while)\b', value):
        return None
    subject = value[:change.start()].strip()
    negated = bool(NEGATION.search(value))
    subject = re.sub(r"\s+(?:did not|does not|do not|didn['’]t|doesn['’]t|failed to|never)$", '', subject)
    subject = re.sub(r'^(?:the|a|an)\s+', '', subject)
    if not NOUN.fullmatch(subject) or NEGATION.search(subject):
        return None
    # An explicit decrease in the exposure reverses how outcome directions compare.
    condition = re.sub(r'^(?:as|when)\s+', '', condition.strip())
    exposure = None
    if condition:
        verbs = list(CHANGE.finditer(condition))
        if len(verbs) != 1 or NEGATION.search(condition):
            return None
        name = condition[:verbs[0].start()].strip().removeprefix('the ').removeprefix('relative ')
        if not NOUN.fullmatch(name):
            return None
        exposure = (name, 1 if UP.match(verbs[0][0]) else -1)
    return subject, 1 if UP.match(change[0]) else -1, negated, exposure


def compare_clauses(left, right):
    first, second = clause(left), clause(right)
    if first is None or second is None:
        return None
    if first[0] != second[0]:
        return 'outcomes_not_matched'
    if first[2] or second[2]:
        return 'negation_needs_review'
    if first[3] and second[3]:
        if first[3][0] != second[3][0]:
            return 'exposures_not_matched'
        opposite = first[1] * first[3][1] != second[1] * second[3][1]
    else:
        opposite = first[1] != second[1]
    return 'opposing_outcome' if opposite else 'matching_direction'
