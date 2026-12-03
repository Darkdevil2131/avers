# Evidence selection within a study

The default worker selector is now `scifact-study-v2`, including in Docker Compose. This changes the evidence chosen for new runs without requiring an opt-in setting. Existing explicit overrides still take precedence, and historical reports retain their recorded policy. Scientific assessment still requires reviewed evidence; better selection is not proof that an answer is true.

The QASPER full-text comparison found first/any evidence-paragraph matches of **1/30 and 2/30** for the previous default, **8/30 and 12/30** for v2, and **7/30 and 11/30** for v3. This small transfer check supports choosing v2 as the default and keeping v3 optional. These 30 fixed reader questions were also used in earlier workload testing; they are not unseen expert acceptance. See [all per-case results](qasper-selection-v3.json). The evaluation's `default` column names the previous lexical selector, frozen for comparison.

## Expanded training, 3 December 2026

`ARES_FINDING_SELECTOR=scifact-expanded-v3` trains the same paper and sentence feature models on 403 eligible labeled claims rather than 91. Both fixed evaluation corpora (including distractor documents), exact duplicate abstract text and repeated evaluation questions are excluded from training. The fixed optimizer and feature definitions were unchanged. The artifact contains 12,056 paper-ranking pairs and 3,416 within-paper pairs; 293 training claims supplied paper-ranking pairs. No held-out labels enter the serving process.

| Cohort | First rationale, v2 | First rationale, v3 | Any rationale, v2 | Any rationale, v3 |
| --- | ---: | ---: | ---: | ---: |
| 50 reference claims | 24/50 | 25/50 | 26/50 | 27/50 |
| 15 additional claims | 8/15 | 10/15 | 9/15 | 11/15 |

These are modest gains on previously inspected development cohorts, not independent scientific validation. All 390 selected spans matched their sources, and each v3 report passed offline replay. Full per-case results are in [expanded-ranker-v3.json](expanded-ranker-v3.json). The 85% first-rationale and 90% any-rationale targets remain unmet. A separate QASPER full-text comparison checks transfer to NLP papers; evidence overlap does not establish correct scientific answers.

The expanded model runs inside the normal worker and can also supply claim-review candidates. Its bundled weights require no API key, network inference or new package. The selected policy and model hash are saved with each report. It remains opt-in; configure the worker with `ARES_FINDING_SELECTOR=scifact-expanded-v3` and restart it to activate. Existing deployments are not automatically changed by a pull request. Roll back to `scifact-study-v2` or `study-diverse-lexical-v4`.

Reproduce using `scripts/evaluate_expanded_ranker.py --train <new-path>` and `--output <new-path>`. `scripts/evaluate_qasper_selection.py --output <new-path>` compares the default, v2 and v3 selectors on 30 fixed full-text reader questions with no generated answers. The public-only evidence-selection workflow reproduces the weights and stored SciFact comparison and retains downloadable results for seven days.

## Earlier within-study model

The `ARES_FINDING_SELECTOR=scifact-study-v2` policy retains the existing learned study ordering and ranks sentences within each study with a second local linear model. It reaches the normal report worker, claim screening, saved execution identity and replay checks. The worker loads the bundled weights without a remote inference call. Roll back explicitly with `scifact-linear-v1` or the earlier `study-diverse-lexical-v4`.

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

Use `ARES_SCIFACT_ARCHIVE` to supply the pinned dataset archive offline. CI performs both comparisons on a standard public runner. The measured improvements do not establish production scientific accuracy.
