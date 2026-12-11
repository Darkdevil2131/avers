# Require an answer span to survive without its surrounding passage

The archived [coverage audit](EXTRACTIVE_EVIDENCE_COVERAGE.md) found two
different problems: needed evidence can be missing from the source representation,
or an eligible exact quote can be left out of the selected list. The latter is
the only scope of this experiment. It cannot recover a value absent from parsed
text or repair a PDF table.

The pinned CPU reader gets the question and original citation window first.
A second read sees the candidate sentence alone. A challenger must return
the **same** positive original character span in both inputs; unresolved
references, disagreement and truncated views abstain. At most eight existing
challengers and the incumbent third quote receive a second read. The weaker of
the two signals determines confidence. The experiment can replace only the
third quote, never the citations or the first two findings. It cannot alter
an assessment. It is not registered as a serving selector.

## Calibrate off-test

Forty QASPER development papers were used for calibration through the existing
authenticated API and queued worker. The model saw the original question and
permitted publication text; the evaluator scored the choices afterwards.
Thirteen questions had at least one challenger with agreeing spans. Across the
ten predeclared margin/relevance settings there were **zero exact extractive
gains**. Two liberal settings each lost one prior annotated-paragraph match.
No setting qualified, so the recorded threshold is null and the replay uses
the incumbent unchanged.

This is a negative result for the tested reader, not a new accuracy claim.
A reader may still be confident on an incomplete or mis-scoped answer even
when its two spans agree. Results on public NLP papers do not establish
cross-domain scientific quality. Do not widen thresholds on exposed cases.

The [20-paper lock](anchor-agreement-holdout.json) was generated before the
calibration ran, by excluding the official test set, prior known development
papers and normalized questions, then using a fixed hash order. No case was
chosen based on an ARES result. The official test and locked development
archive digests are checked on read.

## Reproduce

Prepare the pinned local models and environment from
[the existing reader setup](ANSWER_SPAN_SELECTOR.md). Use the original QASPER
archives and prior [benchmark artifacts](https://github.com/Darkdevil2131/avers/actions/runs/48770541018).

```bash
python -m scripts.evaluate_anchor_agreement fit train-dev.tgz agreement.json
python -m scripts.evaluate_anchor_agreement locked answer-span-target.zip agreement.json fixed30.json
python -m scripts.evaluate_anchor_agreement locked answer-span-other.zip agreement.json fixed80.json
python -m scripts.evaluate_anchor_agreement fresh train-dev.tgz \
  docs/anchor-agreement-holdout.json agreement.json confirmation20.json
```

Returns per-case hashed identities, citation coordinates, exact selected
coordinates and both annotation metrics. The locked runs first verify the
archived citation hashes and replay incumbent coordinates; then they use the
same citations. These archives are regression sets. Confirmation uses a
separately frozen subset, not independent expert release acceptance.

## Verification of the disabled fallback

The disabled policy reproduced every incumbent quote on both archived fixed
sets. A fresh authenticated run on the separately locked 20 articles also
showed no quote changes. These are **incumbent** results, not improvements.

| Cohort | Questions with an aligned extractive annotation | Paragraph first / any | Complete extractive first / any single quote |
| --- | ---: | ---: | ---: |
| Fixed 30 | 19 | 10 / 20 | 4 / 5 |
| Fixed 80 | 55 | 22 / 49 | 3 / 12 |
| Sealed confirmation 20 | 14 | 5 / 10 | 1 / 2 |

The [decision receipt](anchor-agreement-decision-2026-12-11.json)
records the calibration thresholds, corpus and receipt hashes, and
per-case confirmation scores. Software tests: 542 passed, 10
PostgreSQL-dependent tests skipped locally. No live selector changed.
