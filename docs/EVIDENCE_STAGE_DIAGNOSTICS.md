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
