# Full-text evidence diagnostics

From the repository root with the pinned dependencies installed:

```sh
PYTHONPATH=. python scripts/evaluate_qasper_selection.py --diagnostics --backfill --output /tmp/qasper-original.json
PYTHONPATH=. python scripts/evaluate_qasper_selection.py --diagnostics --backfill --separate --output /tmp/qasper-separate.json
```

Each case records where an annotated paragraph or sentence first disappears:
retrieved passage, raw sentence, eligible learned-ranker sentence, final three,
or first result. Passages need at least 30 characters of annotated paragraph
overlap; a sentence must lie entirely inside an annotated paragraph. Matches are
checked against the exact source text and offsets. The diagnostic does not change
the selector, send annotations to the API, or score generated answers.

With lexical retrieval and bounded backfill on the two fixed QASPER cohorts:

| v2 first miss or success | Original 30 | Separate 30 |
| --- | ---: | ---: |
| Passage | 2 | 4 |
| Raw sentence | 2 | 4 |
| Eligible sentence | 0 | 0 |
| Final three | 12 | 11 |
| First result only | 7 | 2 |
| First result matched | 7 | 9 |

Backfill makes annotated evidence available to v2 for 48/60 questions. Ranking
and final selection account for 32 of those misses. This supports testing
question-aware sentence ranking before loosening the eligibility filter. These
are development cohorts and evidence-overlap outcomes, not verified answer
accuracy. The hybrid comparison also emits this diagnostic through the existing
evidence-selection workflow.

## Opt-in question-aware ranker

`ARES_FINDING_SELECTOR=qasper-question-v1` selects a small offline model
trained on the official QASPER v0.3 **training** split. It ranks existing
evidence sentences, not generated answers. The default remains
`scifact-study-v2`. Each replay records and verifies the selected weight hash.

With identical lexical retrieval and backfill, first / top-three annotated
matches were:

| QASPER test papers | Existing v2 | Question ranker |
| --- | ---: | ---: |
| Original 30 | 7 / 14 | 8 / 14 |
| Separate 30 | 9 / 11 | 5 / 12 |
| Next 30 paper-disjoint cases | 4 / 8 | 10 / 10 |
| Total (90) | 20 / 33 | 23 / 36 |

These are counts, out of 30 per row. Model weights were fitted on a separate
training archive, not on any test labels. The candidate sets, benchmark
selection and small sample sizes limit generalization. Annotated paragraph
overlap is not a measure of answer correctness. The regression on the second
cohort rules out enabling this policy by default. It was not evaluated for
SciFact, multi-source reports, unanswerable questions or production loads.

To reproduce from the repository root:

```sh
curl -fL https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-train-dev-v0.3.tgz -o /tmp/qasper-train-dev-v0.3.tgz
PYTHONPATH=. OPENBLAS_NUM_THREADS=1 python scripts/evaluate_question_ranker.py --train-archive /tmp/qasper-train-dev-v0.3.tgz --output /tmp/qasper-question-weights.json
cmp ares/question_weights_v1.json /tmp/qasper-question-weights.json
PYTHONPATH=. python scripts/evaluate_question_ranker.py --output /tmp/qasper-question-results.json
```

Source: [Dasigi et al., *A Dataset of Information-Seeking Questions and Answers
Anchored in Research Papers* (NAACL 2021)](https://aclanthology.org/2021.naacl-main.365/).
