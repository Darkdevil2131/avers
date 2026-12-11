"""Train on official QASPER train only; compare exact spans on disjoint evaluation papers."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import tarfile

import numpy as np

from ares import anchored_ranker, question_context_ranker as context, study_ranker
from scripts.evaluate_qasper_selection import evaluate
from scripts.evaluate_question_ranker import TRAIN_SHA256, load_train
from scripts.qasper_workload import SHA256, read_papers, select_cases

TRAIN_LIMIT = 220
DEV_LIMIT = 60
TEST_LIMIT = 110


def read_dev(archive_path):
    raw = archive_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != TRAIN_SHA256:
        raise ValueError('Unexpected official QASPER training/development archive')
    with tarfile.open(archive_path, 'r:gz') as archive:
        member = archive.getmember('qasper-dev-v0.3.json')
        if not member.isfile() or member.size > 40_000_000:
            raise ValueError('Unexpected QASPER development member')
        with archive.extractfile(member) as stream:
            return json.load(stream)


def reader_development_cases(archive_path):
    # Reserve disjoint paper blocks for third-slot calibration, first-slot
    # calibration, and the first-slot confirmation. None supplies test labels
    # to model fitting.
    from scripts.train_pairwise_evidence import normalized_question

    all_test, dev = read_papers(), read_dev(archive_path)
    test_question_text = {normalized_question(qa['question'])
                          for paper in all_test.values() for qa in paper['qas']}
    clean = {key: dict(paper, qas=[qa for qa in paper['qas']
                                 if normalized_question(qa['question']) not in test_question_text])
             for key, paper in dev.items() if key not in all_test}
    first = select_cases(clean, 40)

    def exclude(group, papers):
        ids = {item['paper_id'] for item in group}
        questions = {normalized_question(item['question']) for item in group}
        return {key: dict(paper, qas=[qa for qa in paper['qas']
                                     if normalized_question(qa['question']) not in questions])
                for key, paper in papers.items() if key not in ids}

    side = select_cases(exclude(first, clean), 32, topics=None)
    confirmation = select_cases(exclude(first + side, clean), 28, topics=None)
    return first + side + confirmation


def match(case, finding):
    left, right = finding['start_offset'], finding['end_offset']
    if not 0 <= left < right <= len(case['source']['text']) or (
            case['source']['text'][left:right] != finding['statement']):
        raise ValueError('Evidence not traceable to the loaded paper')
    return any(a <= left < right <= b for a, b in case['gold_spans'])


def fit(cases):
    batches, ids = [], []

    def collect(case, report):
        positive, negative = [], []
        for finding, row in context.rows(report['citations'], case['question']):
            (positive if match(case, finding) else negative).append(row)
        if positive and negative:
            batches.append((np.asarray(positive)[:, None, :] - np.asarray(negative)[None, :, :])
                           .reshape(-1, len(context.FEATURES)))
            ids.append(case['paper_id'])

    evaluate(cases, backfill_sparse=True, worker_policy=study_ranker.POLICY, observer=collect)
    if not batches:
        raise ValueError('No usable training cases')
    diff = np.vstack(batches)
    sample_weight = np.repeat([1 / (len(batches) * len(batch)) for batch in batches],
                              [len(batch) for batch in batches])
    weights = np.zeros(diff.shape[1])
    for _ in range(600):
        residual = 1 / (1 + np.exp(np.clip(diff @ weights, -40, 40)))
        weights += 0.7 * ((sample_weight * residual) @ diff - 0.025 * weights)
    return {'policy': context.POLICY, 'features': list(context.FEATURES),
            'weights': weights.round(9).tolist(), 'training_sha256': TRAIN_SHA256,
            'training_selected_papers': len(cases), 'training_paper_ids': ids, 'training_pairs': len(diff)}


def compare(cases):
    observations = {}

    def run(name, backfill, policy, shadow=None):
        def collect(case, report):
            key = (case['paper_id'], case['question_id'])
            eligible = any(match(case, f) for f, _ in context.rows(report['citations'], case['question']))

            def record(label, findings):
                hits = [match(case, f) for f in findings]
                observations.setdefault(key, {})[label] = {
                    'first': bool(hits and hits[0]), 'any': any(hits),
                    'spans': len(hits), 'passages': len(report['citations']),
                    'annotated_candidate_available': eligible,
                }
            record(name, report['findings'])
            if shadow:
                record(shadow, context.extract(report['citations'], case['question']))

        evaluate(cases, backfill_sparse=backfill, worker_policy=policy, observer=collect)

    run('baseline', False, study_ranker.POLICY, shadow='context_only')
    run('wider_only', True, study_ranker.POLICY, shadow='context_and_wider')
    run('anchored_wider', True, anchored_ranker.POLICY)
    total = {name: Counter() for name in next(iter(observations.values()))}
    per_case = []
    for (paper, question), outcomes in observations.items():
        per_case.append({'paper_id': paper, 'question_id': question, 'outcomes': outcomes})
        for name, metrics in outcomes.items():
            total[name]['annotated_candidate_available'] += metrics['annotated_candidate_available']
            for metric in ('first', 'any'):
                total[name][metric] += metrics[metric]
                total[name][metric + '_gains'] += metrics[metric] and not outcomes['baseline'][metric]
                total[name][metric + '_losses'] += not metrics[metric] and outcomes['baseline'][metric]
    return {'questions': len(cases), 'scores': total, 'cases': per_case}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('train_archive', type=Path)
    cli.add_argument('action', choices=['train', 'dev', 'test'])
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    if args.output.exists():
        cli.error('Choose a new output path.')
    dev = read_dev(args.train_archive)
    test = read_papers()
    if set(dev) & set(test):
        raise ValueError('Development and test paper IDs overlap')
    if args.action == 'train':
        train = load_train(args.train_archive)
        if set(train) & (set(dev) | set(test)):
            raise ValueError('The training split overlaps evaluation paper IDs')
        out = fit(select_cases(train, TRAIN_LIMIT))
    else:
        trained = set(json.loads(context.ARTIFACT.read_text())['training_paper_ids'])
        papers = dev if args.action == 'dev' else test
        if trained & set(papers):
            raise ValueError('Training papers appeared in the evaluation split')
        cases = select_cases(papers, DEV_LIMIT if args.action == 'dev' else TEST_LIMIT)
        cohorts = {'dev': cases} if args.action == 'dev' else {'target_30': cases[:30], 'other_80': cases[30:]}
        out = {'split': args.action, 'dataset_sha256': TRAIN_SHA256 if args.action == 'dev' else SHA256,
               'selector_sha256': context.load_model()[1], 'cohorts': {}}
        for name, subset in cohorts.items():
            result = compare(subset)
            out['cohorts'][name] = result
            print(name, json.dumps(result['scores'], sort_keys=True), flush=True)
    with args.output.open('x') as stream:
        json.dump(out, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()
