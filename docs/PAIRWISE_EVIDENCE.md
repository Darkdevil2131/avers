# Train a paper-disjoint sentence selector

PR #115 protects existing selections when recovering additional passages. This
experiment addresses a different bottleneck: the annotated paragraph is often
already in the citations, but the selector misses its sentences.

The model starts with the same local cross-encoder and the same retrieved
citations as the opt-in semantic incumbent. It learns a small bounded correction
from score disagreement, query coverage and answer cues. The workers take the
same exact-span eligibility, paragraph diversity and three-finding limits. The
candidate is evaluator-only; the serving selector, protected recovery, claim
assessment and deployment do not change.

The fit uses the first 64 eligible distinct papers in the pinned official
QASPER training split. Papers and normalized questions repeated in development
or test are excluded by identity and text only, without reading evaluation
annotations for the fit.
Training source text reaches the real authenticated API and worker without gold
labels. The offline scorer learns pairs from human-annotated paragraph offsets
after validating the exact sentence bytes against those papers. A healthy
retriever that finds no passages is recorded, contributes no training pairs,
and is still counted as a miss in evaluation. A missing model still fails. Evaluation
rejects overlap in paper, question or content identity. The fixed 30 and 80,
official development 40 and separately sealed 30 are not used to choose the
fitted weights. The sealed fixture excludes the preceding five new test cohorts
and the fixed 110. The model, test receipts, exact scores and paired gains and
losses are published by the workflow, not used to adjust its ranking during any
evaluation run.

A match means an exact source sentence falls inside an annotated evidence
paragraph. It is not independent scientific acceptance, diagnosis, complete
reasoning validation, discovery, or host-capacity evidence. Keep any result with
regressions out of normal serving; inspect attempts on independent papers before
treating a relevance gain as general.
