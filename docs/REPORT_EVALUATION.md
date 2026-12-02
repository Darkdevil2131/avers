# Research report evidence selection, 1 December 2026

Each run submitted the SciFact claim text through the API, queued a real worker job in a disposable SQLite database and read the persisted report. The selector ran without model weights or external search. Each cohort shared its own 1,000 abstracts. Annotated documents were included among distractors. The worker never received their identities or rationale labels with the question. The comparison reran the previous selector against the exact passages from each report.

| Measure | Development cohort | Additional training-split cohort |
| --- | ---: | ---: |
| Annotated claims | 50 | 50 |
| At least one annotated paper retrieved | 50 | 50 |
| At least one complete annotated sentence in cited passages | 39 | 43 |
| First selection matched, previous → revised | 12 → 14 | 11 → 24 |
| Any selection matched, previous → revised | 14 → 15 | 16 → 26 |
| Matching / selected sentences, revised | 18 / 146 | 26 / 142 |
| Reports missing all annotated rationales, revised | 35 | 24 |

Selections count when the quoted span and annotated sentence match by containment in the correct document. The comparison baseline is the BM25 selector that admits explicitly reported results. The revision allows descriptive sentences with strong query overlap and uses passage rank to weight the sentence score. Each assessment remained inconclusive, including all eight additional cases without a supplied rationale per cohort. Abstention here follows the product's review policy. These runs do not measure calibrated scientific verdicts, unrestricted discovery, or production inference.

Development claims excluded IDs in the repository's earlier SciFact evaluation records. The additional cohort used the public training partition, excluded studies cited as evidence in the development partition and used seed 20261201. The additional cases were scored after the selection rule was fixed. This is a public-data comparison, not independent expert acceptance. The study pool is restricted, and ties in retrieval can depend on generated database IDs. The archived counts describe the saved runs.

See [case-level results](report-selection-2026-12-01.json). To repeat in a clean environment with requirements.lock installed, run the following from the repository root. Output files must be new. The script verifies the SHA-256 of the public SciFact archive and accepts ARES_SCIFACT_ARCHIVE for offline use.

```sh
PYTHONPATH=. python scripts/evaluate_research_reports.py --split dev --output /tmp/ares-dev.json
PYTHONPATH=. python scripts/evaluate_research_reports.py --split train --output /tmp/ares-train.json
```

## Additional study-disjoint cohort, 2 December 2026

The evidence report workflow ran on 50 additional publicly annotated claims and eight unannotated controls. We excluded prior benchmark claim IDs and studies annotated for those claims. The corpus contained 1,000 abstracts including the annotated papers. The current selector matched the first rationale on 23/50 and at least one rationale on 25/50. On the same passages the earlier v3 selector matched 16/50 and 21/50 respectively. Retrieval found an annotated paper on 48/50 and a complete rationale sentence on 41/50. All 58 assessments remained inconclusive. Independent expert acceptance and calibrated verdicts remain open.

[Case-level outcomes](report-selection-2026-12-02.json). To reproduce the run with the existing evaluation script:

```sh
ARES_LEXICAL_ONLY=1 PYTHONPATH=. python scripts/evaluate_research_reports.py --split train --exclude-previous-cohorts --output /tmp/ares-study-disjoint.json
```
