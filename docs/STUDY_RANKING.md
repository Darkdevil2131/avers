# Evidence selection within a study

The new optional policy, `ARES_FINDING_SELECTOR=scifact-study-v2`, retains the existing learned study ordering and ranks sentences within each study with a second local linear model. It reaches the normal report worker, claim screening, saved execution identity and replay checks. The worker loads the bundled weights without a remote inference call. Set the policy on the worker and restart it. Roll back with `scifact-linear-v1` or the default `study-diverse-lexical-v4`.

The second model uses 715 annotated sentence comparisons from the existing 91 training claims. Training uses annotated abstracts. Evaluation sends each question through the authenticated API and queued worker against a 1,000-document corpus, then compares both selectors on the same retrieved passages. Public rationale labels remain in the evaluator.

| Cohort | First rationale, linear | First rationale, new | Any rationale, linear | Any rationale, new |
| --- | ---: | ---: | ---: | ---: |
| 50 reference claims | 23/50 | 24/50 | 24/50 | 26/50 |
| 15 additional claims | 7/15 | 8/15 | 7/15 | 9/15 |

The additional cohort excludes ranker training studies and previously annotated evaluation studies. It was already used for the claim-screening comparison in PR #47. Both cohorts are public and have now been inspected during development. Independent expert validation remains pending. First-rationale gains are small and remain below the PDF's 85% target. Any-rationale matches remain below its 90% target.

Retrieved annotated papers remain 46/50 and 14/15. All 390 selected source spans across both selectors matched their stored abstracts. Replay verifies the combined identity of both ranker artifacts. Every case and selected source offset is recorded in [the comparison](study-ranker-v2.json).

To reproduce with the locked application dependencies, run

```bash
PYTHONPATH=. OPENBLAS_NUM_THREADS=1 python scripts/evaluate_study_ranker.py --train /tmp/study-weights.json
cmp /tmp/study-weights.json ares/study_weights_v2.json
PYTHONPATH=. python scripts/evaluate_study_ranker.py --output /tmp/study-comparison.json
cmp /tmp/study-comparison.json docs/study-ranker-v2.json
```

Use `ARES_SCIFACT_ARCHIVE` to supply the pinned dataset archive offline. CI performs both comparisons on a standard public runner. The policy remains opt-in because these small improvements do not establish production scientific accuracy.
