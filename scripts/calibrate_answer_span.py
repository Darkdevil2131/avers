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
from scripts.audit_extractive_coverage import aligned_groups, covers
from scripts.evaluate_question_context import match, read_dev, reader_development_cases
from scripts.evaluate_question_ranker import TRAIN_SHA256
from scripts.evaluate_semantic_evidence import cohort_manifest, evaluate_group, implementation_identity
from scripts.train_pairwise_evidence import normalized_question


def collect(rows, reorder, annotations=None):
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
        # Compute calibration labels after ranking. Never pass annotations to the reader.
        strict_effect = [0] * len(alternatives)
        if annotations is not None:
            _, groups = aligned_groups(case, annotations[(case['paper_id'], case['question_id'])])

            def complete(f):
                a, b = f['start_offset'], f['end_offset']
                match(case, f)  # validate exact original coordinates, irrespective of paragraph match
                return covers(groups, [(a, b)])

            target = baseline[:1] if reorder else baseline
            was_complete = any(complete(f) for f in target)
            kept_complete = not reorder and any(complete(f) for f in baseline[:2])
            strict_effect = [int(kept_complete or complete(f)) - int(was_complete) for f, _, _ in alternatives]
        # Retain only the validation flag and numeric signals; source text stays local.
        measured.append(([(dict(unresolved_reference=candidate.anchor_is_reference(f)), g, r)
                          for f, g, r in alternatives], effect, strict_effect))

    with TemporaryDirectory(prefix='ares-reader-cal-') as d:
        evaluate_group(Path(d), rows, study_ranker.POLICY, hybrid=True, observer=observe,
                       allow_empty_hybrid=True)
    return measured


def choose(rows, *, exact_objective=False):
    variants, accepted = [], []
    for family in candidate.FAMILIES:
        for threshold in candidate.THRESHOLDS:
            effects, exact = Counter(), Counter()
            for options, delta, exact_delta in rows:
                i = candidate.pick(options, family, threshold)
                if i is not None:
                    effects[delta[i]] += 1
                    exact[exact_delta[i]] += 1
            changes = sum(effects.values())
            counts = {'family': family, 'threshold': threshold, 'gains': effects[1],
                      'losses': effects[-1], 'changed': changes}
            if exact_objective:
                counts.update(exact_gains=exact[1], exact_losses=exact[-1])
                qualifies = exact[1] > 0 and not exact[-1] and not effects[-1]
                score = exact[1]
            else:
                qualifies = effects[1] > 0 and not effects[-1]
                score = effects[1]
            variants.append(counts)
            if qualifies:
                accepted.append((score, -changes, threshold, family))
    if not accepted:
        return 'reader_with_relevance', None, variants
    _, _, threshold, family = max(accepted)
    return family, threshold, variants


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--order', action='store_true', help='Calibrate ordering only, preserving all quotes')
    p.add_argument('--exact-objective', action='store_true',
                   help='Require original answer-fragment gains and protect prior paragraph matches')
    args = p.parse_args()
    if args.output.exists():
        p.error('Choose a new calibration artifact')
    model = order if args.order else candidate
    development = reader_development_cases(args.archive)
    cases = development[40:72] if args.order else development[:40]
    annotations = None
    if args.exact_objective:
        papers = read_dev(args.archive)
        annotations = {}
        for c in cases:
            qa, = (q for q in papers[c['paper_id']]['qas'] if q['question_id'] == c['question_id'])
            annotations[c['paper_id'], c['question_id']] = [a['answer'] for a in qa['answers']]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context('spawn')) as pool:
        jobs = [pool.submit(collect, cases[i::2], args.order, annotations) for i in range(2)]
        results = [x for job in jobs for x in job.result()]
    if len(results) != len(cases):
        raise ValueError('Missing development observations')
    family, threshold, variants = choose(results, exact_objective=args.exact_objective)
    artifact = {
        'policy': model.POLICY, 'family': family, 'threshold': threshold,
        'reader_model': candidate.REPO, 'reader_revision': candidate.REVISION,
        'model_sha256': candidate.MODEL_SHA, 'tokenizer_sha256': candidate.TOKENIZER_SHA,
        'incumbent_sha256': incumbent.load_model()[1], 'development_archive_sha256': TRAIN_SHA256,
        'calibration': cohort_manifest(cases),
        'normalized_question_sha256': [
            hashlib.sha256(normalized_question(c['question']).encode()).hexdigest() for c in cases
        ],
        'comparisons': variants, 'candidates_available': sum(bool(options) for options, _, _ in results),
        'implementation': implementation_identity(),
        'scope': 'Calibrated only on development for exact original-source relevance, not truth.',
    }
    if args.exact_objective:
        artifact['objective'] = 'aligned-extractive-answer-v1'
        artifact['objective_sha256'] = hashlib.sha256(
            Path(__file__).read_bytes() + Path(aligned_groups.__code__.co_filename).read_bytes()).hexdigest()
    with args.output.open('x') as out:
        json.dump(artifact, out, indent=2)
        out.write('\n')
    result = next((r for r in variants if r['family'] == family and r['threshold'] == threshold), None)
    print(json.dumps({'development_questions': len(cases), 'candidate_queries': artifact['candidates_available'],
                      'chosen': result, 'threshold': threshold, 'comparisons': variants}))


if __name__ == '__main__':
    main()
