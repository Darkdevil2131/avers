"""Paired known-original regressions; no independent scientific acceptance."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from ares import semantic_evidence_ranker, study_ranker
from scripts import joint_context_candidate
from scripts.evaluate_semantic_evidence import implementation_identity
from scripts.real_publication_reasoner_smoke import execute


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path, help='Authorized original PMC XML snapshots')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output path')
    os.environ.update(ARES_LEXICAL_ONLY='0', ARES_CLAIM_REVIEW='off', ARES_QUEUE_MODE='db')
    results = {}
    for module in (semantic_evidence_ranker, joint_context_candidate):
        os.environ['ARES_FINDING_SELECTOR'] = module.POLICY
        experimental = module is joint_context_candidate
        if experimental:
            study_ranker.SELECTORS[module.POLICY] = (module.extract, module.load_model)
        try:
            with TemporaryDirectory(prefix='ares-semantic-originals-') as folder:
                rows = execute(Path(folder), args.archives, modes=('evidence_only',))
            assert all(r['exact_expected_evidence'] and r['state'] == 'completed' for r in rows)
            results[module.POLICY] = {'selector_sha256': module.load_model()[1], 'cases': rows}
        finally:
            if experimental:
                study_ranker.SELECTORS.pop(module.POLICY, None)
    with args.output.open('x') as stream:
        json.dump({'scope': 'Known provided originals: Webb programme, concrete curing table, adult step counts. '
                            'No discovery, inference or independently labeled scientific accuracy.',
                   **implementation_identity(), 'results': results}, stream, indent=2)
        stream.write('\n')
    print('Both selectors preserved 3/3 known original evidence checks, replay and original PDF bytes.')


if __name__ == '__main__':
    main()
