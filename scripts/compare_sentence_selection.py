"""Compare old and current model-free selection on annotated abstracts from SciFact dev."""

import hashlib
import io
import json
import os
import tarfile
import urllib.request
from pathlib import Path

from ares.agents import extract

ARCHIVE = 'https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz'
DIGEST = '11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be'


def load_corpus(split='dev'):
    cache = os.environ.get('ARES_SCIFACT_ARCHIVE')
    with (open(cache, 'rb') if cache else urllib.request.urlopen(ARCHIVE, timeout=45)) as response:
        raw = response.read(20_000_001)
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError('SciFact archive differs from the pinned release.')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tar:
        def records(name):
            entry = tar.getmember('data/' + name)
            if not entry.isfile() or entry.size > 20_000_000:
                raise ValueError('Unexpected dataset member.')
            return [json.loads(line) for line in tar.extractfile(entry) if line.strip()]
        return records('claims_' + split + '.jsonl'), {str(d['doc_id']): d for d in records('corpus.jsonl')}


def previous_claims():
    seen = set()
    for path in sorted(Path('docs').glob('scifact*.json')):
        data = json.loads(path.read_text())
        def visit(value):
            if isinstance(value, dict):
                if 'claim_id' in value:
                    seen.add(int(value['claim_id']))
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)
        visit(data)
    return seen


def main():
    claims, corpus = load_corpus()
    excluded = previous_claims()
    counts = {policy: dict(top=0, any_match=0, selected=0, matches=0, empty=0)
              for policy in ('original', 'ranked', 'reported', 'passage')}
    cases = []
    for claim in claims:
        if claim['id'] in excluded or not claim.get('evidence'):
            continue
        citations, rationale = [], {}
        for doc_id, groups in sorted(claim['evidence'].items()):
            sentences = corpus[doc_id]['abstract']
            quote = ' '.join(sentences)
            citations.append(dict(source_id=doc_id, study_id=doc_id, label=f'S{len(citations)+1}',
                                  start_offset=0, end_offset=len(quote), quote=quote))
            rationale[doc_id] = {sentences[i] for g in groups for i in g['sentences']}
        case = {'claim_id': claim['id']}
        for policy, total in counts.items():
            findings = extract(citations, claim['claim'], diversify=True, rank_fallback=policy != 'original',
                               include_reported=policy in {'reported', 'passage'}, weight_passages=policy == 'passage')
            if any(f['method'] == 'context-weighted-sentence-reranker-v2' for f in findings):
                raise RuntimeError('This benchmark requires the model-free runtime.')
            hits = [any(f['statement'] in sent or sent in f['statement'] for sent in rationale[f['source_id']])
                    for f in findings]
            total['top'] += bool(hits and hits[0])
            total['any_match'] += any(hits)
            total['selected'] += len(hits)
            total['matches'] += sum(hits)
            total['empty'] += not hits
            case[policy] = hits
        cases.append(case)
    if not cases:
        raise RuntimeError('No eligible annotated claims.')
    print(json.dumps({'scope': 'Given gold abstracts; model-free sentence selection; public development data.',
                      'archive_sha256': DIGEST, 'cases': cases, 'counts': counts}, sort_keys=True))
    rows = [f"Compared {len(cases)} annotated claims outside the previously recorded claim IDs. "
            "All policies received the same annotated abstracts. This measures sentence selection only.",
            "", "| Policy | Top match | Any match | Matching / selected | Empty |",
            "| --- | ---: | ---: | ---: | ---: |"]
    for policy, c in counts.items():
        rows.append(f"| {policy} | {c['top']} | {c['any_match']} | {c['matches']}/{c['selected']} | {c['empty']} |")
    report = '\n'.join(rows) + '\n'
    print(report)
    if 'GITHUB_STEP_SUMMARY' in os.environ:
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as out:
            out.write(report)


if __name__ == '__main__':
    main()
