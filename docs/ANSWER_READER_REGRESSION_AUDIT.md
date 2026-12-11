# Why the answer reader changed the wrong quote

The [replacement run](https://github.com/Darkdevil2131/avers/actions/runs/48770541018)
traded one top-three match for another on its fixed 80 published papers. The
[ordering run](https://github.com/Darkdevil2131/avers/actions/runs/48771929640)
kept all three quotes on every test case and lost one first-place match on
the 26-paper set. The 80-paper ordering arm completed after the earlier
update: it moved two quotes without changing any match (22 first and 49 any).

[The audit receipt](answer-reader-regression-audit-2026-12-11.json) checks the
archived readings against the pinned QASPER publication text and human
paragraph annotations (Dasigi et al., [QASPER release](https://allenai.org/data/qasper)).
It verifies all citation and finding offsets/hashes for the two 80-paper
runs and the 26-paper run: 186 paired case records, with the same 80 papers
counted in two comparisons. No fresh retrieval or generation was performed.
An extra phrase-presence diagnostic compares exact extractive spans from
each annotator separately. Neither a paragraph match nor a phrase match is
a scientific truth or complete-answer judgment.

| Published paper | Decision reproduced from the locked citations | What the anchor actually does |
| --- | --- | --- |
| [Word-embedding instability](https://arxiv.org/abs/1804.09692) | Third-slot gain. | Names both downstream tasks recorded by the annotators: word similarity and POS tagging. |
| [Multi-News](https://arxiv.org/abs/1906.01749) | Third-slot loss. | The reader seized a sentence about human-versus-system significance, rather than the annotated results for the model on the named metrics. The displaced sentence is inside a gold paragraph but describes training, not those metrics by itself. Literal answer phrases do not appear in either selected sentence. A paragraph hit and a sufficient answer are not interchangeable. |
| [Mandarin adpositional supersenses](https://arxiv.org/abs/2003.08437) | First-slot loss on the reader-ordering comparison. | The raw reader treated the unresolved internal label `sec:corpus-annotation` as an answer. The promoted sentence describes high agreement without reporting the requested value. |

The experimental selectors now **abstain** when their chosen answer span
overlaps an unresolved structured reference such as `sec:...` or
`BIBREF1`, including when the reader cropped off the label's prefix. They
do not promote a runner-up after that veto. Ordinary readable references
such as “Figure 2” are unchanged. Calibration uses the same veto without
passing raw quoted text across process boundaries.

Replaying the three changed cases with the original citation and calibration
locks reproduced the archived choices; applying the new guard then preserved
the real task-name gain, retained the original first-ranked quote in the
Mandarin case, and **did not** resolve the Multi-News scope error. These are
exposed-case diagnostics and a format-level correction, not a new independent
test score. Keep the live selector unchanged. A subsequent independent test
should distinguish exact measured results from a broad nearby comparison,
without tuning on the examples above.

## Reproduce

Use the pinned QASPER test archive and verified CPU models from
[the reader setup](ANSWER_SPAN_SELECTOR.md). Download the five named ZIP
artifacts from the two workflow runs linked above. No model download or
calibration is required for basic offline verification; pass the two guard
artifacts for exact reader replay.

```bash
export ARES_QASPER_ARCHIVE=/path/to/qasper-test-and-evaluator-v0.3.tgz
export ARES_ANSWER_READER=/path/to/verified/reader
python -m scripts.audit_answer_reader audit.json \
  answer-span-other.zip answer-order-qa-fresh.zip answer-order-other.zip \
  --span-guard answer-reader-calibration.zip \
  --order-guard answer-order-calibration.zip
```
