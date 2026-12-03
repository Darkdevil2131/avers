"""Compare bounded sparse-corpus retrieval on existing and separate fixed questions."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from ares import study_ranker
from evaluate_expanded_ranker import split, compare
from evaluate_qasper_selection import evaluate
from qasper_workload import read_papers, select_cases


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    os.environ.update(ARES_LEXICAL_ONLY='1',ARES_CLAIM_REVIEW='off',
                      ARES_FINDING_SELECTOR=study_ranker.EXPANDED_POLICY)
    corpus,_,_,cohorts=split()
    result={'scope':'Fixed model weights and cohorts. Separate NLP questions were not used to choose this retrieval rule.',
            'scifact':{},'qasper':{}}
    configurations=[('previous',False,True),('backfill',True,True),('hybrid',True,False)]
    with TemporaryDirectory() as tmp:
        for name,claims,docs in cohorts:
            result['scifact'][name]={}
            for policy,enabled,lexical_only in configurations:
                folder=Path(tmp)/(name+'-'+policy)
                folder.mkdir()
                comparison=compare(folder,corpus,claims,docs,backfill_sparse=enabled,lexical_only=lexical_only)
                result['scifact'][name][policy]=comparison
                print(name,policy,json.dumps(comparison['totals'],sort_keys=True),flush=True)
    cases=select_cases(read_papers(),60)
    original,separate=cases[:30],cases[30:]
    assert not {c['paper_id'] for c in original}.intersection(c['paper_id'] for c in separate)
    assert not {c['question_id'] for c in original}.intersection(c['question_id'] for c in separate)
    for name,selected in [('original',original),('separate',separate)]:
        result['qasper'][name]={}
        for policy,enabled,lexical_only in configurations:
            comparison=evaluate(selected,backfill_sparse=enabled,diagnostics=True,lexical_only=lexical_only)
            result['qasper'][name][policy]=comparison
            print(name,policy,json.dumps(comparison['totals'],sort_keys=True),flush=True)
    from ares.retrieval import DENSE, MODEL, RERANKER_MODEL
    result['models']={'embedding':MODEL,'embedding_sha256':DENSE.artifact_hash,
                      'reranker':RERANKER_MODEL,'reranker_sha256':DENSE.reranker_artifact_hash}
    with args.output.open('x') as stream:
        json.dump(result,stream,indent=2)
        stream.write('\n')


if __name__=='__main__':
    main()
