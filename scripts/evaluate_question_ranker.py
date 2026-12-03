"""Reproduce the opt-in QASPER ranker using paper-disjoint public splits."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import tarfile

import numpy as np

from ares import question_ranker
from scripts.evaluate_qasper_selection import diagnostic_offsets, evaluate
from scripts.qasper_workload import SHA256 as TEST_SHA256, read_papers, select_cases

TRAIN_SHA256 = 'a28fdf966db827bcee3d873107d6b6669864fb7ca8fbf73a192f5e39191bdb5a'
TRAIN_LIMIT = 160
TEST_LIMIT = 90


def load_train(path):
    with path.open('rb') as f:
        if hashlib.sha256(f.read(10_835_857)).hexdigest() != TRAIN_SHA256 or f.read(1):
            raise ValueError('Unexpected archive: use the official QASPER train-dev v0.3')
    with tarfile.open(path, 'r:gz') as archive:
        member = archive.getmember('qasper-train-v0.3.json')
        if not member.isfile() or member.size > 40_000_000:
            raise ValueError('Unexpected QASPER training member')
        with archive.extractfile(member) as stream:
            return json.load(stream)


def fit(train, test):
    cases, groups = [], []
    test_text = {hashlib.sha256(c['source']['text'].casefold().encode()).digest() for c in test}
    test_questions = {' '.join(c['question'].casefold().split()) for c in test}
    train = [c for c in train if hashlib.sha256(c['source']['text'].casefold().encode()).digest() not in test_text
             and ' '.join(c['question'].casefold().split()) not in test_questions]

    def collect(case, report):
        citations = report['citations']
        article = list(question_ranker.rows(citations, case['question']))
        findings = [f for f, _ in article]
        trace = diagnostic_offsets(case, citations, findings, findings, [])
        positive = set(trace['matched_offsets']['eligible_sentence'])
        yes, no = [], []
        for f, row in article:
            (yes if (f['start_offset'], f['end_offset']) in positive else no).append(row)
        if yes and no:
            groups.append(np.asarray(yes)[:, None, :] - np.asarray(no)[None, :, :])
            cases.append(case['paper_id'])

    evaluate(train, backfill_sparse=True, observer=collect)
    if not groups:
        raise ValueError('No training comparisons')
    # Equal weight per question, independent of the number of candidates.
    diff = np.vstack([g.reshape(-1, len(question_ranker.FEATURES)) for g in groups])
    weight = np.repeat([1 / (x.shape[0] * x.shape[1] * len(groups)) for x in groups],
                       [x.shape[0] * x.shape[1] for x in groups])
    parameters = np.zeros(diff.shape[1])
    for _ in range(600):
        residual = 1 / (1 + np.exp(np.clip(diff @ parameters, -40, 40)))
        parameters += 0.7 * ((weight * residual) @ diff - 0.025 * parameters)
    return {'policy': question_ranker.POLICY, 'features': list(question_ranker.FEATURES),
            'weights': parameters.round(9).tolist(), 'training_sha256': TRAIN_SHA256,
            'training_paper_ids': cases, 'training_pairs': len(diff)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train-archive', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    test_papers = read_papers()
    test = select_cases(test_papers, TEST_LIMIT)
    if args.train_archive:
        train_papers = load_train(args.train_archive)
        overlap = set(train_papers) & set(test_papers)
        train = select_cases({k: v for k, v in train_papers.items() if k not in overlap}, TRAIN_LIMIT)
        result = fit(train, test)
    else:
        result = {'dataset_sha256': TEST_SHA256,
                  'selector_sha256': question_ranker.load_model()[1], 'cohorts': {}}
        for offset in range(0, TEST_LIMIT, 30):
            counts, per_case = Counter(), []

            def collect(case, report):
                assert report['execution']['finding_selection'] == question_ranker.POLICY
                candidates = [f for f, _ in question_ranker.rows(report['citations'], case['question'])]
                trace = diagnostic_offsets(case, report['citations'], candidates, candidates, report['findings'])
                counts['question_first'] += bool(trace['matched_offsets']['rank_one'])
                counts['question_any'] += bool(trace['matched_offsets']['final_three'])
                per_case.append({'question_id': case['question_id'], 'diagnostics': trace})

            baseline = evaluate(test[offset:offset + 30], backfill_sparse=True,
                                diagnostics=True, worker_policy=question_ranker.POLICY, observer=collect)
            v2 = [row['stage_diagnostics']['v2'] for row in baseline['cases']]
            exact_baseline = {'v2_first': sum(bool(row['matched_offsets']['rank_one']) for row in v2),
                              'v2_any': sum(bool(row['matched_offsets']['final_three']) for row in v2)}
            result['cohorts'][str(offset)] = {'baseline': exact_baseline, 'question_ranker': dict(counts),
                                               'cases': per_case}
            print(offset, exact_baseline, dict(counts), flush=True)
    with args.output.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()
