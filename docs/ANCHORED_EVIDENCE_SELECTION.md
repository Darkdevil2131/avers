# Anchored evidence selection

When a keyword search starts with one source snapshot, it normally stops at
three passages from that source. Simply widening the search can displace an
existing exact finding. The opt-in policy **study-v2-anchored-backfill-v1**
keeps the first two selected findings and can use the third slot for a
different exact sentence from additional same-snapshot passages. It still
returns at most three findings. If nothing eligible is found, the original
selection is unchanged.

The collector is bounded to eight passages, lexical mode, one existing
snapshot, and a non-draft question. It does not enable external search, relax
draft/source filters, mix sources, accept catalogue abstracts as supplements,
or create a verdict. An investigate run with a selected supplement can offer
it to the local reasoner alongside two original passages without exceeding the
three-passage limit. All candidates still require human review.

## Measured on real papers

| Test | First match, old → new | Any of three, old → new | Any gains / losses |
| --- | --- | --- | --- |
| Same 30 papers and simultaneous API workload as #107 | 9 → 9 | 13 → 14 | 3 / 2 |
| 60 separate official development papers, one isolated project per paper | 15 → 15 | 19 → 23 | 5 / 1 |
| Same target 30, each in its own disposable database | 8 → 8 | 12 → 15 | 4 / 1 |
| 80 other papers from the official test split, isolated databases | 22 → 22 | 32 → 35 | 6 / 3 |

The shared workload and isolated-database tests are separate measurements;
compare changes within the same row. All findings matched their recorded
source text exactly. Relevance required the exact location to fall within
a QASPER reader-annotated paragraph; this is not a scientific verdict.
The proposed contextual learner was trained on 220 distinct training-split
papers (131 contributed 4,973 comparisons). It is **not** a serving policy:
combined with wider retrieval it regressed on the separate 80-paper cohort
(31 any matches versus 32 for the baseline). Wide retrieval alone also lowered
first-place matches. No test annotations were used to fit weights.

The [per-paper receipt](anchored-evidence-replay-2026-12-10.json) includes wins,
losses and unchanged cases. On the separate 80, wider search exposed eligible
annotated sentences in 59 of 80 questions (up from 39), but the three findings
selected evidence in only 35. Both passage retrieval and selection still need
work. Three known original-paper Space, Technology and adult observational
health draft regressions also passed; these only verify the existing workflow
did not regress. Draft questions do not use the new backfill.

A [pinned local Qwen replay](anchored-reasoner-case-2026-12-10.json) on
arXiv:1610.03955 completed in 14.325 seconds and received S1, S2 and the
selected supplement S4 rather than the first three citations. It generated
one candidate for human review but did **not** use S4 for its candidate.
This shows the new evidence reaches the model, not better model reasoning.

## Reproduce

Use the existing pinned requirements. The official QASPER v0.3 archives are
checked against their SHA-256 before use. To compare against the current default
on the same 30-paper workload (use a new result filename for each run):

```sh
export PYTHONPATH=. ARES_LEXICAL_ONLY=1 ARES_CLAIM_REVIEW=off HF_HUB_OFFLINE=1
ARES_FINDING_SELECTOR=scifact-study-v2 ARES_PASSAGE_BACKFILL=0 \
  python scripts/inference_soak_check.py --corpus qasper --mode evidence_only \
  --users 30 --rounds 1 --output /tmp/ares-original.json
ARES_FINDING_SELECTOR=study-v2-anchored-backfill-v1 ARES_PASSAGE_BACKFILL=1 \
  python scripts/inference_soak_check.py --corpus qasper --mode evidence_only \
  --users 30 --rounds 1 --output /tmp/ares-anchor.json
```

With the official train/dev archive locally, run
`python -m scripts.evaluate_question_context /path/to/qasper-train-dev-v0.3.tgz dev /tmp/ares-dev.json`
or use `test` in place of `dev`. The production defaults are unchanged.
Do not turn this opt-in experiment on broadly based on these results alone.

Dataset: Dasigi et al., [QASPER](https://aclanthology.org/2021.naacl-main.365/).
These are provided published NLP-paper excerpts, not an independently reviewed
Space/Medicine/Technology scientific validation set or an intended-host test.
