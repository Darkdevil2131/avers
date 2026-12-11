# Locate missing answer-bearing quotes

The existing paragraph match measures whether a quote lies in a paragraph
an annotator marked as evidence. A nearby training sentence can count as
a match. This separate, stricter diagnostic requires **all extractive
fragments from one annotator** to align within that annotator's original
evidence passages. It then traces the same coordinates through the saved
citations, eligible quote candidates, and final slots. It does not count
partial words, truncated decimals, stitched fragments, or matches from
another annotator's paragraph. An answer without alignable extractive
labels is unscorable under this metric, not wrong.

No serving settings, evidence, or verdicts are changed. The result is a
coverage diagnostic for extractive annotations, not a claim of scientific
correctness or full-answer evaluation. A benchmark may omit data, and one
annotation does not cover all legitimate answers.

## What the real-paper audit found

This replays the verified citation coordinates from the previous
[replacement run](https://github.com/Darkdevil2131/avers/actions/runs/48770541018)
and [ordering run](https://github.com/Darkdevil2131/avers/actions/runs/48771929640).
The same 80 papers appear in both runs: 186 paired records across 106
distinct papers, with human labels from the pinned QASPER v0.3 release.
No fresh discovery, retrieval, or model inference is used in the audit.

| Incumbent stage | Fixed 80 | Additional 26 |
| --- | ---: | ---: |
| Has a fully aligned extractive annotation | 55 | 14 |
| Citation windows omit some required fragments | 14 | 2 |
| Citations contain all fragments, but eligible candidates drop some | 5 | 0 |
| Eligible fragments exist only across multiple quotes | 9 | 2 |
| A single complete eligible quote was not selected | 15 | 7 |
| A single complete quote was selected below first | 9 | 0 |
| First quote contains a complete aligned annotation | 3 | 3 |

The 55 and 14 are denominators for the stage rows; 25 and 12 cases,
respectively, have no fully aligned extractive annotation. The prior
replacement added one complete quote on the fixed 80 and lost none by
this narrower metric. It still traded one broad paragraph match for
another. Prior ordering made no complete-fragment gain on either set.
The [compact receipt](extractive-evidence-coverage-2026-12-11.json)
contains case IDs, exact coordinates for the actionable rows, and the
input receipt digests. It does not republish paper text.

### The Multi-News example

The [original publisher PDF, page 7](https://aclanthology.org/P19-1102.pdf#page=7)
has the R-1, R-2 and R-SU results in Table 6. For Hi-MAP they are
43.47, 14.89 and 17.41, respectively. Table 5 is a different dataset, and
the human ratings are a separate evaluation. The pinned QASPER
serialization contains none of those three scores. Its aligned fragments
describe comparisons and are not labels for the numerical table cells.
The exact scores cannot be recovered by reordering the archived text
alone. A future original-file run must bind the table's dataset, model
and column together; this audit does not add that ingestion.

## Run the audit and stricter calibration

Download the three named ZIP receipts from their original workflow runs:
`answer-span-other`, `answer-order-other`, and `answer-order-qa-fresh`.
Point `ARES_QASPER_ARCHIVE` to the official pinned test archive, then run:

```bash
python -m scripts.audit_extractive_coverage coverage.json \
  answer-span-other.zip answer-order-other.zip answer-order-qa-fresh.zip
```

The experimental reader's optional `--exact-objective` development
calibration requires a gain in complete extractive coverage, no exact
coverage loss and no paragraph-match loss. Last-slot calibration measures
coverage anywhere in the selected quotes; `--order` measures first place.
The first 40 and separate 32 official development papers are used,
respectively. Labels are read after generating candidate choices and
never enter model input. The existing calibration objective remains the
default. A disabled threshold means the incumbent is selected unchanged.

```bash
# Use the verified models and environment in ANSWER_SPAN_SELECTOR.md.
python -m scripts.calibrate_answer_span train-dev.tgz exact-span-guard.json --exact-objective
python -m scripts.calibrate_answer_span train-dev.tgz exact-order-guard.json --exact-objective --order
```

If a threshold qualifies, freeze it before comparing on separate papers
and report both exact and paragraph changes by case. A development gain
does not authorize enabling the reader. Use the cases reported here to
understand failure modes; do not tune or certify future selectors on
these exposed samples.
