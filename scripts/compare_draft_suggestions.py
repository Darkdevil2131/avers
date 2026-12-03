"""Compare distinct suggestions against separate regression and public development labels."""
import hashlib
import json
import subprocess
from urllib.request import urlopen

from ares import draft_review
from ares.documents import parse_bioc
from ares.pdf_documents import parse_pdf
from ares.text_spans import sentence_spans
from scripts.whole_draft_space_case import ANNOTATION, create_draft

BASE = '8fc7967'
# Count concrete observational or computed scientific propositions. Exclude
# reviews' aims, forecasts, broad motivation, and sentences with missing entities.
PUBLIC = {
    'PMC12501172': {5},
    'PMC11550449': {6, 9, 10},
}


def metrics(expected, candidates, suggest):
    found = {item['quote'] for item in suggest(candidates) if item['suggested_claim']}
    return {'correct': len(found & expected), 'annotated': len(expected), 'suggested': len(found),
            'missed': sorted(expected - found), 'extra': sorted(found - expected)}


def evaluate():
    old = {'__package__': 'ares'}
    exec(subprocess.check_output(['git', 'show', BASE + ':ares/draft_review.py'], text=True), old)
    doc = parse_pdf(create_draft(), 'CC0')
    excerpts, capped = draft_review.draft_excerpts(doc['text'], doc['document']['locations'])
    assert not capped
    expected = set(ANNOTATION)
    cases = {'WASP-107b regression': {'before': metrics(expected, excerpts, old['suggest_claims']),
                                      'after': metrics(expected, excerpts, draft_review.suggest_claims)}}
    for identifier, labels in PUBLIC.items():
        url = 'https://www.ncbi.nlm.nih.gov/research/bionlp/RESTful/pmcoa.cgi/BioC_json/' + identifier + '/unicode'
        with urlopen(url, timeout=15) as response:
            raw = response.read(4_000_001)
        document = parse_bioc(raw, identifier)
        abstract = next(item for item in json.loads(raw)[0]['documents'][0]['passages']
                        if item['infons'].get('section_type') == 'ABSTRACT')['text']
        sentences = [abstract[start:end] for start, end in sentence_spans(abstract)]
        assert len(sentences) == 10
        candidates, capped = draft_review.draft_excerpts(abstract, [
            {'page': 1, 'start': 0, 'end': len(abstract), 'method': 'text_layer'},
        ])
        assert not capped
        targets = {sentences[i - 1] for i in labels}
        cases[identifier] = {'title': document['title'], 'license': document['license_status'],
                             'abstract_sha256': hashlib.sha256(abstract.encode()).hexdigest(),
                             'before': metrics(targets, candidates, old['suggest_claims']),
                             'after': metrics(targets, candidates, draft_review.suggest_claims)}
    print(json.dumps(cases, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    evaluate()
