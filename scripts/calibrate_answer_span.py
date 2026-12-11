"""Choose or reject the extractive quote gate on development papers only."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

from ares import semantic_evidence_ranker as incumbent, study_ranker
from scripts import answer_span_candidate as candidate
from scripts import answer_order_candidate as order
from scripts.evaluate_question_context import match, reader_development_cases
from scripts.evaluate_question_ranker import TRAIN_SHA256
from scripts.evaluate_semantic_evidence import cohort_manifest, evaluate_group, implementation_identity
from scripts.train_pairwise_evidence import normalized_question


def collect(rows, reorder):
    measured = []
    model = order if reorder else candidate

    def observe(case, report):
        baseline, alternatives = model.options(report['citations'], case['question'])
        if reorder:
            before = bool(baseline and match(case, baseline[0]))
            effect = [int(match(case, f)) - int(before) for f, _, _ in alternatives]
        else:
            before = any(match(case, f) for f in baseline)
            protected = any(match(case, f) for f in baseline[:2])
            effect = [int(protected or match(case, f)) - int(before) for f, _, _ in alternatives]
        # Retain only the validation flag and numeric signals; source text stays local.
        measured.append(([(dict(unresolved_reference=candidate.anchor_is_reference(f)), g, r)
                          for f, g, r in alternatives], effect))

    with TemporaryDirectory(prefix='ares-reader-cal-') as d:
        evaluate_group(Path(d), rows, study_ranker.POLICY, hybrid=True, observer=observe,
                       allow_empty_hybrid=True)
    return measured


def choose(rows):
    variants, accepted = [], []
    for family in candidate.FAMILIES:
        for threshold in candidate.THRESHOLDS:
            effects = Counter()
            for options, delta in rows:
                i = candidate.pick(options, family, threshold)
                if i is not None:
                    effects[delta[i]] += 1
            changes = sum(effects.values())
            counts = {'family': family, 'threshold': threshold, 'gains': effects[1],
                      'losses': effects[-1], 'changed': changes}
            variants.append(counts)
            if effects[1] > 0 and not effects[-1]:
                accepted.append((effects[1], -changes, threshold, family))
    if not accepted:
        return 'reader_with_relevance', None, variants
    _, _, threshold, family = max(accepted)
    return family, threshold, variants


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--order', action='store_true', help='Calibrate ordering only, preserving all quotes')
    args = p.parse_args()
    if args.output.exists():
        p.error('Choose a new calibration artifact')
    model = order if args.order else candidate
    development = reader_development_cases(args.archive)
    cases = development[40:72] if args.order else development[:40]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context('spawn')) as pool:
        jobs = [pool.submit(collect, cases[i::2], args.order) for i in range(2)]
        results = [x for job in jobs for x in job.result()]
    family, threshold, variants = choose(results)
    artifact = {
        'policy': model.POLICY, 'family': family, 'threshold': threshold,
        'reader_model': candidate.REPO, 'reader_revision': candidate.REVISION,
        'model_sha256': candidate.MODEL_SHA, 'tokenizer_sha256': candidate.TOKENIZER_SHA,
        'incumbent_sha256': incumbent.load_model()[1], 'development_archive_sha256': TRAIN_SHA256,
        'calibration': cohort_manifest(cases),
        'normalized_question_sha256': [
            hashlib.sha256(normalized_question(c['question']).encode()).hexdigest() for c in cases
        ],
        'comparisons': variants, 'candidates_available': sum(bool(rows) for rows, _ in results),
        'implementation': implementation_identity(),
        'scope': 'Calibrated only on development for exact original-source relevance, not truth.',
    }
    with args.output.open('x') as out:
        json.dump(artifact, out, indent=2)
        out.write('\n')
    result = next((r for r in variants if r['family'] == family and r['threshold'] == threshold), None)
    print(json.dumps({'development_questions': len(cases), 'candidate_queries': artifact['candidates_available'],
                      'chosen': result, 'threshold': threshold, 'comparisons': variants}))


if __name__ == '__main__':
    main()
