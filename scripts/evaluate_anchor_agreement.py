"""Calibrate anchor agreement off-test and compare exact quotes with fixed citations."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from multiprocessing import get_context
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from ares import semantic_evidence_ranker as incumbent, study_ranker
from scripts import anchor_agreement_candidate as candidate, answer_span_candidate as reader
from scripts.audit_answer_reader import BASE, DOC_NAMES, audit, digest, keys, paper_case, read_artifact, require
from scripts.audit_extractive_coverage import aligned_groups, covers
from scripts.evaluate_question_context import match, read_dev, reader_development_cases
from scripts.evaluate_question_ranker import TRAIN_SHA256
from scripts.evaluate_semantic_evidence import cohort_manifest, evaluate_group, implementation_identity
from scripts.qasper_workload import SHA256, read_papers, select_cases
from scripts.train_pairwise_evidence import normalized_question

METRICS = ('paragraph_first', 'paragraph_any', 'extractive_first', 'extractive_any')


def labels(case, papers):
    qa, = (q for q in papers[case['paper_id']]['qas'] if q['question_id'] == case['question_id'])
    return aligned_groups(case, [a['answer'] for a in qa['answers']])[1]


def observations(case, findings, groups):
    paragraph = [match(case, f) for f in findings]  # also verifies exact wording and bounds
    exact = [covers(groups, [(f['start_offset'], f['end_offset'])]) for f in findings]
    return dict(zip(METRICS, (bool(paragraph and paragraph[0]), any(paragraph),
                              bool(exact and exact[0]), any(exact)), strict=True))


def seal(archive, out):
    dev, test = read_dev(archive), read_papers()
    known = reader_development_cases(archive)
    documents = Path(__file__).resolve().parents[1] / 'docs'
    prior = set(test) | {c['paper_id'] for c in known}
    for file in documents.glob('*.json'):
        prior.update(re.findall(r'(?<![0-9.])\d{4}\.\d{4,5}(?![0-9.])', file.read_text()))
    reserved = {normalized_question(q['question']) for key, paper in (test | dev).items()
                if key in prior for q in paper['qas']}
    available = {k: dict(p, qas=[q for q in p['qas'] if normalized_question(q['question']) not in reserved])
                 for k, p in dev.items() if k not in prior}
    # Hash order fixes sampling independently of outcomes and paper contents.
    order = sorted(available, key=lambda k: digest('ares-anchor-agreement-fresh-v1:' + k))
    cases = []
    for key in order:
        try:
            cases.extend(select_cases({key: available[key]}, 1, topics=None))
        except ValueError:
            continue
        if len(cases) == 20:
            break
    if len(cases) != 20:
        raise ValueError('Not enough distinct, previously unused development paper IDs')
    write(out, {'policy': candidate.POLICY, 'development_archive_sha256': TRAIN_SHA256,
                'cases': cohort_manifest(cases)})


def evaluate_slice(cases, groups, guard=None):
    rows = []

    def observe(case, report):
        citation = report['citations']
        gold = groups[(case['paper_id'], case['question_id'])]
        findings, trials = candidate.options(citation, case['question'])
        before = observations(case, findings, gold)
        if guard is None:
            alternatives = [candidate.select(citation, findings, [trial], 'reader_margin', 1.)
                            if trial[1] >= 1. else findings for trial in trials]
            after = [observations(case, f, gold) for f in alternatives]
            rows.append((before, [(None, a, r) for _, a, r in trials], after))
        else:
            result = candidate.select(citation, findings, trials, guard['family'], guard['threshold'])
            rows.append(case_row(case, citation, findings, result, gold))

    with TemporaryDirectory(prefix='ares-anchor-agreement-') as folder:
        evaluate_group(Path(folder), cases, study_ranker.POLICY, hybrid=True, observer=observe,
                       allow_empty_hybrid=True)
    if len(rows) != len(cases):
        raise ValueError('The authenticated replay did not observe every case')
    return rows


def gather(cases, papers, workers, guard=None):
    groups = {(c['paper_id'], c['question_id']): labels(c, papers) for c in cases}
    if workers == 1:
        return evaluate_slice(cases, groups, guard)
    with ProcessPoolExecutor(max_workers=workers, mp_context=get_context('spawn')) as pool:
        slices = [pool.submit(evaluate_slice, cases[i::workers], groups, guard) for i in range(workers)]
        return [row for f in slices for row in f.result()]


def choose(rows):
    results, accepted = [], []
    for family, weight in reader.FAMILIES.items():
        for threshold in reader.THRESHOLDS:
            delta = Counter()
            changes = 0
            for before, trials, alternatives in rows:
                if not trials:
                    continue
                i = max(range(len(trials)), key=lambda i: trials[i][1] + weight * trials[i][2])
                _, margin, relevance = trials[i]
                if margin < 1. or margin + weight * relevance < threshold:
                    continue
                changes += 1
                for metric in METRICS:
                    d = int(alternatives[i][metric]) - int(before[metric])
                    if d:
                        delta[f"{metric}_{'gain' if d > 0 else 'loss'}"] += 1
            result = {'family': family, 'threshold': threshold, 'changed': changes,
                      'gain': {m: delta[m + '_gain'] for m in METRICS},
                      'loss': {m: delta[m + '_loss'] for m in METRICS}}
            results.append(result)
            if result['gain']['extractive_any'] and not any(result['loss'].values()):
                accepted.append((result['gain']['extractive_any'], -changes, threshold, family))
    if not accepted:
        return 'reader_margin', None, results
    _, _, threshold, family = max(accepted)
    return family, threshold, results


def configuration():
    entries = [Path(candidate.__file__), Path(reader.__file__), Path(__file__)]
    return {'policy': candidate.POLICY, 'reader_model_sha256': reader.MODEL_SHA,
            'reader_tokenizer_sha256': reader.TOKENIZER_SHA,
            'incumbent_sha256': incumbent.load_model()[1],
            'candidate_code_sha256': hashlib.sha256(b'\0'.join(p.read_bytes() for p in entries)).hexdigest(),
            'development_archive_sha256': TRAIN_SHA256}


def write(out, payload):
    with out.open('x', encoding='utf-8') as stream:
        json.dump(payload, stream, indent=2)
        stream.write('\n')


def fit(archive, out, workers):
    dev = read_dev(archive)
    cases = reader_development_cases(archive)[:40]
    rows = gather(cases, dev, workers)
    family, threshold, tried = choose(rows)
    result = {**configuration(), **implementation_identity(), 'training_cohort': cohort_manifest(cases),
              'family': family, 'threshold': threshold,
              'trials': tried, 'candidate_queries': sum(bool(trials) for _, trials, _ in rows)}
    write(out, result)
    print(json.dumps({k: result[k] for k in ('family','threshold','candidate_queries','trials')}))


def checked_guard(path):
    data = json.loads(path.read_text())
    require(all(data.get(k) == v for k, v in configuration().items()), 'Calibration identity mismatch')
    require(data['family'] in reader.FAMILIES and data['threshold'] in (*reader.THRESHOLDS, None),
            'Calibration policy is not allowed')
    return data


def case_row(case, citations, before, after, groups):
    def spans(findings):
        return [(f['start_offset'], f['end_offset']) for f in findings]
    require(spans(before)[:2] == spans(after)[:2], 'Protected quotes changed')
    require(all(any(c['label'] == f['citation'] and c['source_id'] == f['source_id']
                    and c['start_offset'] <= f['start_offset'] < f['end_offset'] <= c['end_offset']
                    for c in citations) for f in [*before, *after]), 'Selection is outside its original citation')
    return {'paper_id': case['paper_id'], 'question_id': case['question_id'],
            'question_sha256': digest(case['question']), 'aligned': bool(groups),
            'citations': [[c['start_offset'], c['end_offset'], digest(c['quote'])] for c in citations],
            'old': {'spans': spans(before), 'scores': observations(case, before, groups)},
            'new': {'spans': spans(after), 'scores': observations(case, after, groups)}}


def tally(rows):
    counts = Counter()
    for r in rows:
        counts['aligned'] += r['aligned']
        counts['changed'] += r['old']['spans'] != r['new']['spans']
        for metric in METRICS:
            old, new = r['old']['scores'][metric], r['new']['scores'][metric]
            counts[metric + '_old'] += old
            counts[metric + '_new'] += new
            counts[metric + '_gain'] += new and not old
            counts[metric + '_loss'] += old and not new
    return dict(counts)


def locked_slice(meta_list, base, guard):
    rows, papers = [], read_papers()
    for meta, historical in zip(meta_list, base, strict=True):
        case, _ = paper_case(papers, meta)
        text, source = case['source']['text'], case['paper_id']
        citations = [dict(label=f'S{i+1}', source_id=source, study_id=source, origin='user_supplied',
                          url=case['source']['url'], quote=text[a:b], digest=meta['text_sha256'],
                          start_offset=a, end_offset=b)
                     for i, (a, b, _) in enumerate(historical['citation_coordinates'])]
        if guard['threshold'] is None:
            before = after = incumbent.extract(citations, case['question'])
        else:
            before, trials = candidate.options(citations, case['question'])
            after = candidate.select(citations, before, trials, guard['family'], guard['threshold'])
        require([(f['start_offset'], f['end_offset']) for f in before] == keys(historical),
                'Pinned incumbent did not replay the archived choices')
        rows.append(case_row(case, citations, before, after, labels(case, papers)))
    return rows


def locked(path, artifact, out, workers):
    guard = checked_guard(artifact)
    report, sha = read_artifact(path, DOC_NAMES)
    checked = audit(report, sha, read_papers())
    base, meta = report['cases'][BASE], report['cohort']
    require(not ({r['paper_id'] for r in meta} & {r['paper_id'] for r in guard['training_cohort']}),
            'Archived test overlaps calibration')
    if workers == 1:
        rows = locked_slice(meta, base, guard)
    else:
        with ProcessPoolExecutor(max_workers=workers, mp_context=get_context('spawn')) as pool:
            jobs = [pool.submit(locked_slice, meta[i::workers], base[i::workers], guard) for i in range(workers)]
            rows = [r for job in jobs for r in job.result()]
    result = {'arm': 'locked_original_citations', 'split': checked['split'], 'source_receipt_sha256': sha,
              'test_archive_sha256': SHA256, 'guard_sha256': hashlib.sha256(artifact.read_bytes()).hexdigest(),
              'questions': len(rows), 'scores': tally(rows), 'cases': rows}
    write(out, result)
    print(json.dumps(result['scores']))


def fresh(archive, manifest, artifact, out, workers):
    guard = checked_guard(artifact)
    canon = json.loads(manifest.read_text())
    require(canon['policy'] == candidate.POLICY and canon['development_archive_sha256'] == TRAIN_SHA256,
            'Foreign holdout manifest')
    dev = read_dev(archive)
    cases = [paper_case(dev, m)[0] for m in canon['cases']]
    ids = {c['paper_id'] for c in cases}
    require(len(cases) == len(ids) == 20 and not ids & ({m['paper_id'] for m in guard['training_cohort']} | set(read_papers())),
            'Holdout IDs overlap calibration or official test')
    rows = gather(cases, dev, workers, guard)
    result = {'arm': 'authenticated_unseen_development_subset', 'questions': len(rows),
              'holdout_manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest(),
              'guard_sha256': hashlib.sha256(artifact.read_bytes()).hexdigest(),
              'scores': tally(rows), 'cases': rows}
    write(out, result)
    print(json.dumps(result['scores']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    commands = {'seal': ('archive', 'out'), 'fit': ('archive', 'out'),
                'locked': ('path', 'artifact', 'out'), 'fresh': ('archive', 'manifest', 'artifact', 'out')}
    for command, names in commands.items():
        mode = sub.add_parser(command)
        for name in names:
            mode.add_argument(name, type=Path)
        if command != 'seal':
            mode.add_argument('--workers', type=int, choices=(1, 2), default=2)
    args = vars(parser.parse_args())
    fn = globals()[args.pop('command')]
    if args['out'].exists():
        parser.error('Choose a new output path')
    fn(**args)


if __name__ == '__main__':
    main()
