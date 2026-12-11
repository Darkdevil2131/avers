import math
import re
from collections import Counter
from . import critic_clauses
from .evidence import compare_reviewed_findings
from .exposure import compare_exposure, extract_exposure
from .study_identifiers import diversify_evidence, evidence_identity, study_identifier
from .text_spans import sentence_spans
WORDS=re.compile(r'[A-Za-z][A-Za-z-]{2,}')
STOP=set('the and with from that this were was are for not but study studies results effect effects'.split())
DIRECTION=re.compile(r'\b(increas\w*|decreas\w*|reduc\w*|improv\w*|associated|correlat\w*|no significant|not associated|did not)\b',re.I)
NUMBER=re.compile(r'(?<!\w)(?:n\s*=\s*)?[-+]?\d+(?:\.\d+)?\s*(?:%|mg|kg|mm|cm|°C|K|days?|hours?|months?|years?)?',re.I)
REFERENCE_MARKER = re.compile(r'\[\s*\d+(?:\s*[,;–-]\s*\d+)*\s*\]')
def terms(value):return set(w.lower() for w in WORDS.findall(value))-STOP
def plan(question):
    words=terms(question)
    kind='comparison' if re.search(r'\b(vs|versus|compare|better|outperform)\b',question,re.I) else 'mechanism' if re.search(r'\b(why|mechanism|cause|how)\b',question,re.I) else 'evidence_review'
    return {'objective':question,'task_type':kind,'search_terms':sorted(words)[:20],
            'decisions':[{'action':'retrieve_project_evidence','reason':'Inspect existing project evidence before requesting new documents'},
                         {'action':'check_context_and_counterevidence','reason':'Matching text alone cannot establish a scientific conclusion'}],
            'budgets':{'search_requests':2,'fulltext_documents':4,'citation_depth':1,'passages':8,'deadline_seconds':180},
            'planner':'explicit-policy-v1','general_reasoning_model':False}
REPORTED_RESULT = re.compile(
    r'\b(?:found|observed|demonstrated|showed|revealed|reported|predicted|identified|'
    r'detected|measured|confirmed|accounted for|corresponded to|was higher|was lower)\b', re.I)
PLANNED_RESULT = re.compile(r'\b(?:aim(?:s|ed)?|hypothesi[sz]e[d]?|will|would|could|propos(?:e|ed)|whether)\b', re.I)
QUESTION_WORDS = set('what where which when how why does did can have has showed found observed reported measured results'.split())


def rank_lexical_findings(findings, question, *, include_reported=False, passage_order=None):
    """Score eligible observation sentences using BM25 over this run's candidate sentences."""
    eligible = []
    frequencies = Counter()
    query = terms(question)
    for finding in findings:
        statement = finding['statement']
        # A neutral methods sentence can contain the requested measurements.
        if not DIRECTION.search(statement) and not extract_exposure(statement, finding['start_offset']):
            shared = (terms(statement) & query) - QUESTION_WORDS
            descriptive = (passage_order is not None and len(shared) >= 3
                           and len(shared) >= 0.4 * len(query - QUESTION_WORDS))
            if (not include_reported or len(shared) < 2 or not (REPORTED_RESULT.search(statement) or descriptive)
                    or PLANNED_RESULT.search(statement) or statement.rstrip().endswith('?')):
                continue
        words = [word.casefold() for word in WORDS.findall(statement) if word.casefold() not in STOP]
        if words:
            counts = Counter(words)
            eligible.append((finding, counts, len(words)))
            frequencies.update(counts.keys())
    if not eligible:
        return []
    size = len(eligible)
    average = sum(length for _, _, length in eligible) / size
    ranked = []
    for finding, counts, length in eligible:
        score = 0.0
        for term in sorted(query.intersection(counts)):
            inverse_frequency = math.log1p((size - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
            normalizer = 1.2 * (0.25 + 0.75 * length / average)
            score += inverse_frequency * counts[term] * 2.2 / (counts[term] + normalizer)
        method = 'lexical-sentence-bm25-v1'
        if passage_order is not None:
            # The retriever ranked the complete passage. Preserve a bounded part of
            # that signal when a short sentence shares words with several papers.
            score *= 1.0 + 1.0 / (1 + passage_order[finding['citation']])
            method = 'passage-weighted-lexical-v1'
        ranked.append(dict(finding, method=method, selection_score=score))
    return sorted(ranked, key=lambda finding: -finding['selection_score'])


def finding_candidates(citations, question, *, require_query_term=True):
    """Extract candidates verbatim; no generated claims or guessed study attributes."""
    findings=[];q=terms(question)
    seen=set()
    for citation in citations:
        if citation.get('origin','').endswith('_metadata'):continue
        text=citation['quote']
        if len(findings)>=80:break
        for left,right in sentence_spans(text):
            value=text[left:right]
            if len(value)<30 or (require_query_term and not (terms(value)&q)):continue
            identity=(citation['source_id'],value)
            if identity in seen:continue
            seen.add(identity)
            start=citation['start_offset']+left
            references = list(REFERENCE_MARKER.finditer(value))
            numbers = [m.group().strip() for m in NUMBER.finditer(value)
                       if not any(ref.start() <= m.start() < ref.end() for ref in references)]
            design=next((d for d in ['randomized','observational','retrospective','in vitro','simulation','cohort','systematic review'] if d in value.lower()),None)
            findings.append({'source_id':citation['source_id'],'citation':citation['label'],'statement':value,
                             'start_offset':start,'end_offset':start+len(value),'measurements':numbers,
                             'study_design':design,'context_verified':False,'method':'extractive-pattern-v1',
                             'passage_relevance_score':citation.get('rerank_score'),'status':'candidate','limitations':['Sentence-level extraction; study context and scientific interpretation require review']})
            if len(findings)>=80:break
    return findings


def extract(citations,question, *, diversify=False, rank_fallback=False, include_reported=False, weight_passages=False):
    findings = finding_candidates(citations, question)
    if not findings:return []
    try:
        from .retrieval import DENSE
        scores=DENSE.rerank(question,[f['statement'] for f in findings])
        for finding,score in zip(findings,scores):
            finding['sentence_relevance_score']=float(score)
            finding['selection_score']=float(score) if finding['passage_relevance_score'] is None else .75*float(score)+.25*float(finding['passage_relevance_score'])
            finding['method']='context-weighted-sentence-reranker-v2'
        findings.sort(key=lambda f:-f['selection_score'])
    except (ImportError,OSError,ValueError,RuntimeError):
        if rank_fallback:
            passage_order = {c['label']: i for i, c in enumerate(citations)} if weight_passages else None
            findings = rank_lexical_findings(findings, question, include_reported=include_reported,
                                             passage_order=passage_order)
        else:
            findings=[f for f in findings if DIRECTION.search(f['statement'])]
    return select_findings(findings, citations, diversify)


def select_findings(findings, citations, diversify):
    # Keep a small review queue; scores measure relevance, never entailment/truth.
    if diversify:
        by_label = {citation['label']: citation for citation in citations}
        # The citation's digest identifies exact copies even with different URLs.
        ranked = [dict(item, digest=by_label[item['citation']].get('digest')) for item in findings]
        selected = diversify_evidence(ranked, 3, identity=lambda item: evidence_identity(by_label[item['citation']]))
        for finding in selected:
            finding.pop('digest')
    else:
        selected = findings[:3]
    for finding in selected:
        finding['reported_exposure'] = extract_exposure(finding['statement'], finding['start_offset'])
    return selected

def extract_for_report(citations, question):
    return extract(citations, question, diversify=True, rank_fallback=True, include_reported=True, weight_passages=True)


def critique(findings,citations,reviewed_contexts=None, *, compare_outcomes=False):
    pairs=[]
    comparison_notes = []
    sources={c['label']:c for c in citations}
    identities = {label: study_identifier(c.get('study_id') or c['url']) for label, c in sources.items()}
    for index,left in enumerate(findings):
        for right in findings[index+1:]:
            if left['source_id']==right['source_id']:continue
            a,b=terms(left['statement']),terms(right['statement'])
            overlap=len(a&b)/max(1,len(a|b))
            negative=lambda s:bool(re.search(r'\b(no significant|not associated|did not|no effect)\b',s,re.I))
            direction=proposal_critic({'statement':left['statement'],'basis_quote':right['statement']})['direction_check']
            opposing=direction['opposing_direction_words']
            negated=negative(left['statement'])!=negative(right['statement'])
            signal = 'opposing_direction' if opposing else 'different_negation'
            flagged = overlap >= .35 and (opposing or negated)
            context = compare_reviewed_findings(left, right, reviewed_contexts or {})
            if compare_outcomes:
                comparison = critic_clauses.compare_clauses(left['statement'], right['statement'])
                if context['state'] in {'review-conflict', 'context-mismatched'}:
                    comparison = context['state']
                elif direction['different_named_levels']:
                    comparison = 'exposure_levels_differ'
                if comparison == 'opposing_outcome':
                    flagged, signal = True, 'opposing_main_clause_direction'
                elif comparison is not None:
                    if flagged or comparison in {'review-conflict', 'context-mismatched', 'negation_needs_review'}:
                        comparison_notes.append({'left': left['citation'], 'right': right['citation'],
                                                 'reason': comparison, 'reviewed_context': context})
                    flagged = False
            if flagged:
                left_identity = identities.get(left['citation'])
                same_study = bool(left_identity and left_identity == identities.get(right['citation']))
                pairs.append({'left':left['citation'],'right':right['citation'],'state':'potential_disagreement',
                              'reason':('Explicit outcome clauses have opposing directions' if signal == 'opposing_main_clause_direction'
                                        else 'Related wording with opposing direction words' if opposing else 'Related wording with different negation')+'; context is not verified',
                              'left_statement':left['statement'],'right_statement':right['statement'],
                              'signal':signal,
                              'same_study_identifier':same_study,
                              'reviewed_context':context,
                              'reported_exposure_comparison':compare_exposure(left, right),
                              'review_questions':['Do both findings measure the same outcome with compatible units?',
                                                  'Do population or material, exposure, comparator and timeframe match?',
                                                  'Do uncertainty intervals and study designs justify comparing the effects?',
                                                  'Are these independent studies or multiple reports of the same study?'],
                              'context_verified':False,'automatic_verdict':False})
    groups={}
    for label, identity in identities.items():
        groups.setdefault(identity, []).append(label)
    return {**({'comparison_notes': comparison_notes} if compare_outcomes else {}),
            'potential_disagreements':pairs[:12],'study_identifier_groups':list(groups.values()),
            'independence_verified':False,'missing_checks':['Full study context','Risk of bias','Independent study identity','Expert scientific appraisal'],
            'decision':'abstain_from_scientific_verdict','reason':'Extractive candidates and retrieval scores do not validate scientific support'}
def propose(findings,question):
    if not findings:return []
    anchor=findings[0]
    return [{'kind':'replication_candidate','statement':'Test whether the relationship in the cited observation replicates under independently controlled conditions.',
             'basis_quote':anchor['statement'],'source_id':anchor['source_id'],'citation':anchor['citation'],
             'mechanism':'Not established by the extracted sentence; requires a domain-specific mechanism before experimental approval.',
             'falsification':'A preregistered independent replication fails to reproduce the stated relationship within a justified uncertainty bound.',
             'experiment_plan':{'design':'Independent replication proposal','required_inputs':['Operational definitions','Population or material','Comparator or control','Measurement protocol','Effect estimate and variance','Domain-specific safety review'],
                                'sample_size':None,'reason':'Sample size cannot be chosen without an effect target, variance, design, and error criteria'},
             'novelty':'not assessed','status':'proposal_needs_review','experiment_executed':False}]


def propose_exposure_test(findings, criticism):
    """Use quoted coating observations to draft one controlled comparison for review."""
    by_quote = {(finding['citation'], finding['statement']): finding for finding in findings}
    pairs = criticism['potential_disagreements']
    for pair in pairs:
        if pair['signal'] not in {'opposing_direction', 'opposing_main_clause_direction'} or pair['same_study_identifier']:
            continue
        left = by_quote[(pair['left'], pair['left_statement'])]
        right = by_quote[(pair['right'], pair['right_statement'])]
        if not all(re.search(r'\bcoatings?\b', item['statement'], re.I) for item in (left, right)):
            continue
        context = pair['reviewed_context']
        if context['state'] == 'review-conflict':
            continue
        required_matches = {'subject', 'variable', 'units', 'population_or_material', 'outcome', 'measurement', 'study_design'}
        if context['state'] == 'context-mismatched' and required_matches.intersection(context['fields']):
            continue
        comparisons = pair['reported_exposure_comparison']
        if len(comparisons) != 3 or comparisons[0]['left']['stage'] != 'exposure':
            continue
        differences = [item for item in comparisons if item['state'] == 'differs']
        if len(differences) != 1:
            continue
        contrast = differences[0]
        field = contrast['field'].replace('_', ' ')
        references = [
            {key: finding[key] for key in ('citation', 'source_id', 'statement', 'start_offset', 'end_offset')}
            for finding in (left, right)
        ]
        return {
            'kind': 'exposure_comparison_candidate',
            'statement': f'Changing exposure {field} may change the measured coating response under otherwise matched conditions.',
            'basis_quote': left['statement'],
            'source_id': left['source_id'],
            'citation': left['citation'],
            'evidence_refs': references,
            'mechanism': f'Exposure {field} is one possible explanation for the reported difference. A physical mechanism remains unspecified.',
            'falsification': 'An adequately powered comparison whose confidence interval lies within a preregistered equivalence margin would count against a practically meaningful difference.',
            'experiment_plan': {
                'design': 'Controlled two-group coating comparison',
                'contrast': contrast,
                'matching_reported_conditions': [item for item in comparisons if item['state'] == 'matches'],
                'controls': 'Use the same coating and substrate, hold other exposure conditions constant, and measure the same outcome with the same protocol.',
                'required_inputs': [
                    'Confirm the coating, substrate, exposure stage, and measured outcome in both sources.',
                    'Confirm that the quoted values are suitable setpoints for the comparison.',
                    'Specify the measurement protocol, independent experimental unit, and assignment method.',
                    'Set an equivalence margin and estimate variance before choosing a sample size.',
                    'Complete a domain-specific safety review.',
                ],
                'sample_size': None,
                'reason': 'The expected variance, equivalence margin and power target are unspecified.',
            },
            'novelty': 'not assessed',
            'status': 'proposal_needs_review',
            'experiment_executed': False,
        }
    return None


_DIRECTIONAL_RELATIONSHIP = re.compile(
    r'(?P<outcome>[a-z][a-z -]*?) (?:would )?'
    r'(?P<outcome_change>increase[sd]?|decrease[sd]?) (?:when|as) '
    r'(?P<exposure>[a-z][a-z -]*?) (?P<exposure_change>increase[sd]?|decrease[sd]?)\.?'
)
_AMBIGUOUS_SUBJECT = re.compile(
    r"\b(?:and|or|when|as|if|only|unless|before|after|during|no|not|never|without|"
    r"would|could|should|might|may|will|can|must)\b"
)


def _directional_relationship(text):
    """Parse only simple outcome-change as exposure-change statements."""
    match = _DIRECTIONAL_RELATIONSHIP.fullmatch(' '.join(text.lower().split()))
    if match is None:
        return None
    outcome = match['outcome'].removeprefix('the ').strip()
    exposure = match['exposure'].removeprefix('the ').strip()
    if outcome == exposure or any(_AMBIGUOUS_SUBJECT.search(name) for name in (outcome, exposure)):
        return None
    same_direction = match['outcome_change'].startswith('increase') == match['exposure_change'].startswith('increase')
    return (outcome, exposure), same_direction


def _falsification_status(statement, falsification):
    prediction = _directional_relationship(statement)
    observation = _directional_relationship(falsification)
    if prediction is None or observation is None or prediction[0] != observation[0]:
        return 'requires_review'
    if prediction[1] == observation[1]:
        return 'restates_directional_relationship'
    return 'opposes_directional_relationship'


def proposal_critic(proposal):
    """Reject simple observable inconsistencies; passing is not scientific validation."""
    hypothesis=proposal.get('statement','').lower()
    quote=proposal.get('basis_quote','').lower()
    mechanism=proposal.get('mechanism','').lower()
    reasons=[]
    def direction(value):
        # "Did not increase" may mean stable or decreased. Never invert it into
        # a positive/negative effect, or interpret absence of significance as one.
        if re.search(r"\b(not|no|never|without|neither|failed to)\b|n['’]t\b",value):
            return 0, 'negation_requires_context_review'
        # Comparative adjectives can describe exposure/dose, not the outcome:
        # "adhesion increased at lower humidity" is not mixed direction.
        up=bool(re.search(r'\b(increase[sd]?|increasing|improve[sd]?|improving)\b',value))
        down=bool(re.search(r'\b(decrease[sd]?|decreasing|reduce[sd]?|reducing)\b',value))
        if up and down:return 0, 'mixed_directions_require_context_review'
        if up or down:return (1 if up else -1), 'explicit_direction_word'
        # Bare "higher/lower" remains ambiguous; require a predicative phrase.
        up=bool(re.search(r'\b(?:is|are|was|were|became|becomes)\s+higher\b',value))
        down=bool(re.search(r'\b(?:is|are|was|were|became|becomes)\s+lower\b',value))
        if up != down:return (1 if up else -1), 'predicative_comparison'
        return 0, 'direction_not_established'
    (a,a_reason),(b,b_reason)=direction(hypothesis),direction(quote)
    # Different explicitly named levels are not automatically contradictory.
    # This is a narrow wording signal; it does not establish study comparability.
    def level_mentions(value):
        levels={}
        for match in re.finditer(r'\b(high|higher|low|lower)\s+([a-z][a-z-]{2,})\b', value):
            level='high' if match.group(1) in ('high','higher') else 'low'
            levels.setdefault(match.group(2),set()).add(level)
        return levels
    hypothesis_levels=level_mentions(hypothesis)
    quote_levels=level_mentions(quote)
    distinct_levels=any(hypothesis_levels[term].isdisjoint(quote_levels[term])
                        for term in hypothesis_levels.keys() & quote_levels.keys())
    shared=len(terms(hypothesis)&terms(quote))/max(1,len(terms(hypothesis)))
    opposing_words=a*b==-1 and shared>=.3
    opposition=opposing_words and not distinct_levels
    if opposition:
        reasons.append('Proposed direction opposes its cited observation without a validated reconciliation')
    if any(x in mechanism for x in ('not supported by the evidence','contradicts the evidence')):
        reasons.append('The generated mechanism explicitly disclaims its own evidential support')
    falsification_status = _falsification_status(hypothesis, proposal.get('falsification', ''))
    if falsification_status == 'restates_directional_relationship':
        reasons.append('The proposed falsifier restates the hypothesis’s directional relationship')
    return {'accepted_as_candidate':not reasons,'reasons':reasons,'scientific_validation':False,
            'falsification_check':{'status':falsification_status, 'context_verified':False},
            'direction_check':{'status':'potential_opposition' if opposition else 'requires_review' if not a or not b or shared<.3 or distinct_levels else 'no_opposition_detected',
                               'hypothesis_basis':a_reason,'evidence_basis':b_reason,
                               'context_verified':False,
                               'different_named_levels':distinct_levels,
                               'opposing_direction_words':opposing_words},
            'limitations':['Direction words do not verify matching outcomes, populations, exposures or causal support.',
                           'A proposal not rejected by these rules still requires scientific review.']}
