"""Read real NLP papers and reader questions from the pinned AllenAI QASPER test release."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tarfile
import urllib.request

URL = 'https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-test-and-evaluator-v0.3.tgz'
SHA256 = '72a52a41193e2838b8074f80ac074b94f956b84886c36a61c58a7df4171bdd72'
MAX_BYTES = 3_865_061
TOPICS = re.compile(r'translation|summari[sz]|question answering|parsing|dialog(?:ue)?|text classification|'
                    r'language model|entity recognition|word embeddings?|machine reading', re.I)


def read_papers():
    cache = os.environ.get('ARES_QASPER_ARCHIVE')
    with (Path(cache).open('rb') if cache else urllib.request.urlopen(URL, timeout=45)) as stream:
        data = stream.read(MAX_BYTES + 1)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('QASPER test archive differs from the pinned release')
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
        member = next(item for item in archive if item.name.lstrip('./') == 'qasper-test-v0.3.json')
        if not member.isfile() or member.size > 45_000_000:
            raise ValueError('Unexpected QASPER JSON member')
        return json.loads(archive.extractfile(member).read())


def select_cases(papers, count, *, topics=TOPICS):
    cases = []
    for paper_id, paper in sorted(papers.items()):
        if topics is not None and not topics.search(paper['title']):
            continue
        paragraphs = [s for block in paper['full_text'] for s in
                      [block.get('section_name'), *block['paragraphs']] if s]
        parts = [paper['abstract'] or '', *paragraphs]
        combined = '\n\n'.join(parts)
        text = combined.strip()
        span_by_text = {}
        start = len(text) - len(combined.rstrip())
        for part in parts:
            left = start + len(part) - len(part.lstrip())
            end = start + len(part.rstrip())
            if part.strip():
                span_by_text.setdefault(part.strip(), []).append((left, end))
            start += len(part) + 2
        if not 1 <= len(text) <= 100_000:
            continue
        for qa in paper['qas']:
            question = qa['question']
            if not 8 <= len(question) <= 2000:
                continue
            # Labels stay in the evaluator, never in either the submitted question or the source metadata.
            gold = sorted({para.strip() for annotation in qa['answers'] for para in annotation['answer']['evidence']
                           if isinstance(para, str) and len(para.strip()) >= 30 and para.strip() in span_by_text})
            if not gold:
                continue
            cases.append({'paper_id': paper_id, 'question_id': qa['question_id'],
                          'question': question, 'gold': gold,
                          'gold_spans': sorted(span for para in gold for span in span_by_text[para]),
                          'source': {'url': 'https://arxiv.org/abs/' + paper_id,
                                     'study_id': paper_id, 'title': paper['title'], 'text': text,
                                     'license_status': 'QASPER v0.3, Dasigi et al. 2021, CC BY 4.0 (dataset).'}})
            break
        if len(cases) == count:
            return cases
    raise ValueError(f'Found only {len(cases)} eligible distinct QASPER papers for {count} users')
