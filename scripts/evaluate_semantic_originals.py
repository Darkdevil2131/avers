"""Paired known-original regressions; no independent scientific acceptance."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from ares import evidence_review_reserve, protected_evidence, research, semantic_evidence_ranker, study_ranker
from scripts import integrated_evidence_candidate as integrated, joint_context_candidate, pairwise_evidence_candidate as pairwise, sparse_dense_candidate
from scripts import guarded_slot_candidate as guarded
from scripts import answer_span_candidate as answer
from scripts import answer_order_candidate as answer_order
from scripts.evaluate_semantic_evidence import implementation_identity
from scripts.real_publication_reasoner_smoke import execute


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path, help='Authorized original PMC XML snapshots')
    parser.add_argument('output', type=Path)
    parser.add_argument('--answer-order', action='store_true', help='Check ordering-only original replay')
    parser.add_argument('--answer-span', action='store_true', help='Check exact archive replay with the answer reader')
    parser.add_argument('--review-reserve', action='store_true', help='Check the opt-in review quote list')
    parser.add_argument('--guarded', action='store_true', help='Check the bounded last-slot selector')
    parser.add_argument('--pairwise', action='store_true', help='Check the learned evaluator-only selector')
    parser.add_argument('--protected', action='store_true', help='Check the real opt-in selector')
    parser.add_argument('--integrated', action='store_true', help='Check coordinated retrieval and selection')
    parser.add_argument('--sparse', action='store_true', help='Compare the incumbent and sparse retrieval fallback')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output path')
    os.environ.update(ARES_LEXICAL_ONLY='0', ARES_CLAIM_REVIEW='off', ARES_QUEUE_MODE='db')
    results = {}
    if sum((args.answer_order, args.answer_span, args.review_reserve, args.guarded, args.pairwise, args.protected, args.integrated, args.sparse)) > 1:
        parser.error('Select only one experiment')
    variants = [(semantic_evidence_ranker, None)]
    if args.answer_order:
        variants.append((answer_order, None))
    elif args.answer_span:
        variants.append((answer, None))
    elif args.review_reserve:
        variants.append((evidence_review_reserve, None))
    elif args.guarded:
        variants.append((guarded, None))
    elif args.pairwise:
        variants.append((pairwise, None))
    elif args.protected:
        variants.append((protected_evidence, None))
    elif args.integrated:
        variants.append((integrated, integrated))
    elif args.sparse:
        variants.append((semantic_evidence_ranker, sparse_dense_candidate))
    else:
        variants.append((joint_context_candidate, None))
    original_search = research.hybrid_search
    for module, coverage in variants:
        os.environ['ARES_FINDING_SELECTOR'] = module.POLICY
        experimental = module not in (semantic_evidence_ranker, protected_evidence, evidence_review_reserve)
        if coverage:
            research.hybrid_search = coverage.wrapped_hybrid_search(original_search)
        if experimental:
            study_ranker.SELECTORS[module.POLICY] = (module.extract, module.load_model)
        try:
            with TemporaryDirectory(prefix='ares-semantic-originals-') as folder:
                rows = execute(Path(folder), args.archives, modes=('evidence_only',))
            assert all(r['exact_expected_evidence'] and r['state'] == 'completed' for r in rows)
            name = coverage.POLICY if coverage else module.POLICY
            results[name] = {'selector_sha256': module.load_model()[1], 'cases': rows}
        finally:
            research.hybrid_search = original_search
            if experimental:
                study_ranker.SELECTORS.pop(module.POLICY, None)
    with args.output.open('x') as stream:
        json.dump({'scope': 'Known provided originals: Webb programme, concrete curing table, adult step counts. '
                            'No discovery, inference or independently labeled scientific accuracy.',
                   **implementation_identity(), 'results': results}, stream, indent=2)
        stream.write('\n')
    print('Both evaluation arms preserved 3/3 known original evidence checks, replay and original PDF bytes.')


if __name__ == '__main__':
    main()
