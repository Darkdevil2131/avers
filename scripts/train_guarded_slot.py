"""Learn only a last-slot gain/loss decision from official train and development."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ares import semantic_evidence_ranker as incumbent, study_ranker
from scripts import guarded_slot_candidate as model
from scripts.evaluate_question_context import match, read_dev
from scripts.evaluate_question_ranker import load_train, TRAIN_SHA256
from scripts.evaluate_semantic_evidence import cohort_manifest, evaluate_group, implementation_identity
from scripts.qasper_workload import read_papers, select_cases
from scripts.train_pairwise_evidence import normalized_question, training_cases


def collect(cases):
    rows = []

    def observer(case, report):
        _, findings, options = model.options(report['citations'], case['question'])
        previous = any(match(case, finding) for finding in findings)
        anchored = any(match(case, finding) for finding in findings[:2])
        ratings = [int(anchored or match(case, row)) - int(previous) for row, _ in options]
        rows.append((case['paper_id'], [(None, vector) for _, vector in options], ratings))

    with TemporaryDirectory(prefix='ares-slot-train-') as d:
        evaluate_group(Path(d), cases, study_ranker.POLICY, hybrid=True, observer=observer,
                       allow_empty_hybrid=True)
    return rows


def fit_families(groups):
    enabled = [(vectors, outcomes) for _, vectors, outcomes in groups if vectors]
    vectors, labels, sample, tagged = [], [], [], []
    for choices, outcomes in enabled:
        vectors.extend(v for _, v in choices)
        labels.extend(outcomes)
        sample.extend([1 / (len(enabled) * len(outcomes))] * len(outcomes))
        meaningful = max(1, sum(bool(y) for y in outcomes))
        tagged.extend([1 / meaningful if y else .03 / len(outcomes) for y in outcomes])
    if len(enabled) < 20 or not any(y > 0 for y in labels) or not any(y < 0 for y in labels):
        raise ValueError('Insufficient actual promotion gains or losses to fit a guarded swap')
    x, y, pooled = np.asarray(vectors), np.asarray(labels), np.asarray(sample)
    tagged = np.asarray(tagged) / sum(tagged)
    penalty = .04 * np.eye(x.shape[1])

    def ridge(sample_weight):
        return np.round(np.linalg.solve(
            x.T @ (x * sample_weight[:, None]) + penalty,
            x.T @ (sample_weight * y)), 8)

    def lexical(names):
        weights = np.zeros(x.shape[1])
        for label, score in names.items():
            weights[model.FEATURES.index(label)] = score
        return weights

    families = {
        'average_utility': ridge(pooled),
        # Neutral cases often just contain an already-correct top-two finding.
        # Make the model learn from the cases where a substitution matters.
        'decisive_utility': ridge(tagged),
        'independent_paragraph': lexical({'paragraph_score_delta': 1.0,
                                          'prior_delta': .35, 'additional_query_coverage': .25}),
        'answer_coverage': lexical({'additional_query_coverage': .65,
                                     'delta_rare_query_overlap': .70,
                                     'delta_context_query_overlap': .25, 'prior_delta': .35,
                                     'delta_quantity_answer': .40, 'delta_method_answer': .15}),
    }
    return families, dict(Counter(str(v) for v in labels))


def calibrate(groups, families):
    accepted, receipts = [], {}
    for name, weights in families.items():
        proposed = []
        for _, choices, outcomes in groups:
            if choices:
                i, score = model.pick(choices, weights)
                proposed.append((score, outcomes[i]))
        options = []
        for cutoff in {score for score, _ in proposed}:
            counts = Counter(effect for score, effect in proposed if score >= cutoff)
            changed = sum(counts.values())
            if counts[1] and not counts[-1]:
                options.append((counts[1], -changed, cutoff))
        if options:
            gained, negative_changes, cutoff = max(options)
            accepted.append((gained, negative_changes, name, cutoff))
            receipts[name] = {'gains': gained, 'losses': 0, 'swaps': -negative_changes,
                              'cutoff': cutoff, 'considered': len(proposed)}
        else:
            receipts[name] = {'gains': 0, 'losses': 0, 'swaps': 0, 'cutoff': None,
                              'considered': len(proposed)}
    if not accepted:
        return 'average_utility', None, receipts
    _, _, name, cutoff = max(accepted)
    return name, cutoff, receipts


def normalized(rows):
    return [hashlib.sha256(normalized_question(r['question']).encode()).hexdigest() for r in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new model artifact')
    train, dev, test = load_train(args.archive), read_dev(args.archive), read_papers()
    training = training_cases(train, test, dev)
    # Calibration never sees fixed or sealed evaluation papers or their labels.
    test_questions = {normalized_question(qa['question'])
                      for paper in test.values() for qa in paper['qas']}
    clean_dev = {key: dict(paper, qas=[qa for qa in paper['qas']
                                     if normalized_question(qa['question']) not in test_questions])
                 for key, paper in dev.items() if key not in test and key not in train}
    calib = select_cases(clean_dev, 40)
    all_cases = [*training, *calib]
    assert len(set(r['paper_id'] for r in all_cases)) == len(all_cases)
    assert not (set(normalized(training)) & set(normalized(calib)))
    # Partition training and dev together to reuse the prepared CPU models.
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context('spawn')) as pool:
        jobs = [pool.submit(collect, all_cases[i::2]) for i in range(2)]
        choices = [r for job in jobs for r in job.result()]
    order = {r['paper_id']: i for i, r in enumerate(all_cases)}
    choices.sort(key=lambda r: order[r[0]])
    families, labels = fit_families(choices[:len(training)])
    family, cutoff, outcomes = calibrate(choices[len(training):], families)
    weights = families[family]
    artifact = {
        'policy': model.POLICY, 'features': list(model.FEATURES), 'weights': weights.tolist(),
        'incumbent_sha256': incumbent.load_model()[1], 'training_archive_sha256': TRAIN_SHA256,
        'training': cohort_manifest(training), 'calibration': cohort_manifest(calib),
        'reserved_questions_normalized_sha256': normalized(all_cases),
        'train_pair_labels': labels, 'cutoff': cutoff, 'selected_family': family,
        'calibration_stats': outcomes[family], 'calibration_family_trials': outcomes,
        'implementation': implementation_identity(),
        'scope': 'Exact annotated passages from real published papers, not scientific acceptance.',
    }
    with args.output.open('x') as out:
        json.dump(artifact, out, indent=2)
        out.write('\n')
    print(json.dumps({'training': len(training), 'calibration': len(calib),
                      'train_pair_labels': labels, 'family': family, 'cutoff': cutoff,
                      'calibration_stats': outcomes[family], 'trials': outcomes}))


if __name__ == '__main__':
    main()
