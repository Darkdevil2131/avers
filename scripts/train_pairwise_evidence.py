"""Fit the evaluator-only residual from authenticated official-train reports."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ares import semantic_evidence_ranker as incumbent, study_ranker
from scripts import pairwise_evidence_candidate as model
from scripts.evaluate_question_context import match, read_dev
from scripts.evaluate_question_ranker import load_train, TRAIN_SHA256
from scripts.evaluate_semantic_evidence import cohort_manifest, evaluate_group, implementation_identity
from scripts.qasper_workload import read_papers, select_cases


def collect(cases):
    groups, empty = [], []

    def observer(case, report):
        if not report['citations']:
            empty.append(case['paper_id'])
            return
        _, ranked, prior, features = model.rows(report['citations'], case['question'])
        order = np.argsort(-prior, kind='stable')
        hits = [match(case, finding) for finding, _, _ in ranked]
        positives = [i for i in order if hits[i]][:8]
        negatives = [i for i in order if not hits[i]][:24]
        if positives and negatives:
            diff = features[positives, None, :] - features[None, negatives, :]
            fixed = prior[positives, None] - prior[None, negatives]
            groups.append((case['paper_id'], diff.reshape(-1, len(model.FEATURES)), fixed.ravel()))

    with TemporaryDirectory(prefix='ares-train-residual-') as d:
        evaluate_group(Path(d), cases, study_ranker.POLICY, hybrid=True, observer=observer,
                       allow_empty_hybrid=True)
    return groups, empty


def fit(groups):
    if len(groups) < 12:
        raise ValueError('Insufficient annotated training pairs in retrieved evidence')
    diff = np.vstack([x[1] for x in groups])
    margin = np.concatenate([x[2] for x in groups])
    coeff = np.repeat([1 / (len(g[1]) * len(groups)) for g in groups], [len(g[1]) for g in groups])
    weights = np.zeros(len(model.FEATURES))
    for _ in range(500):
        loss_grad = 1 / (1 + np.exp(np.clip(margin + diff @ weights, -40, 40)))
        weights = np.clip(weights + .35 * ((coeff * loss_grad) @ diff - .04 * weights),
                          -model.WEIGHT_CAP, model.WEIGHT_CAP)
    return weights.round(8).tolist(), len(diff)


def normalized_question(question):
    return ' '.join(question.casefold().split())


def training_cases(train, test, dev):
    # Reused generic prompts can leak a question pattern across different
    # papers. Exclude them using text/identities only, never evaluation labels.
    blocked = set(test) | set(dev)
    blocked_questions = {
        normalized_question(qa['question'])
        for split in (test, dev) for paper in split.values() for qa in paper['qas']
    }
    eligible = {
        key: dict(paper, qas=[qa for qa in paper['qas']
                              if normalized_question(qa['question']) not in blocked_questions])
        for key, paper in train.items() if key not in blocked
    }
    return select_cases(eligible, 64)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('training_archive', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--workers', type=int, default=2, choices=(1, 2))
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new model artifact')
    train = load_train(args.training_archive)
    chosen = training_cases(train, read_papers(), read_dev(args.training_archive))
    if args.workers == 2:
        with ProcessPoolExecutor(max_workers=2, mp_context=get_context('spawn')) as pool:
            jobs = [pool.submit(collect, chosen[i:i + 32]) for i in (0, 32)]
            partitions = [job.result() for job in jobs]
        groups = [g for rows, _ in partitions for g in rows]
        empty = [paper for _, papers in partitions for paper in papers]
    else:
        groups, empty = collect(chosen)
    weights, pairs = fit(groups)
    artifact = {
        'policy': model.POLICY, 'features': list(model.FEATURES), 'weights': weights,
        'training_archive_sha256': TRAIN_SHA256, 'training': cohort_manifest(chosen),
        'training_questions_normalized_sha256': [
            hashlib.sha256(normalized_question(c['question']).encode()).hexdigest() for c in chosen
        ],
        'empty_training_reports': empty,
        'annotated_training_papers': [g[0] for g in groups], 'training_pairs': pairs,
        'incumbent_sha256': incumbent.load_model()[1], 'implementation': implementation_identity(),
        'fitted_at': datetime.now(timezone.utc).isoformat(),
        'scope': 'Official train only. Human-annotated evidence paragraph matching, not claim correctness.',
    }
    with args.output.open('x') as out:
        json.dump(artifact, out, indent=2)
        out.write('\n')
    print(json.dumps({'training_papers': len(chosen), 'usable': len(groups), 'empty_reports': len(empty), 'pairs': pairs, 'weights': weights}))


if __name__ == '__main__':
    main()
