# Show an overlooked quote without replacing a finding

The guarded-third-finding experiment in PR #117 lost three correct matches on
the fixed 30-paper held-out set. It is retained as an evaluator experiment,
not used for serving. An additional candidate is now tested in a separate
opt-in worker policy, `ARES_FINDING_SELECTOR=semantic-review-reserve-v1`.
Prepare the same local semantic models as the existing semantic selector.

The primary findings keep the same order and exact offsets. Two different
existing ranking signals may surface up to two distinct quotes already present
in the cited passages of a single retrieved source. No new sources are queried.
The exact source links and offsets are retained in JSON, report text and the
browser. An additional quote is for review, not a fourth or fifth result,
not confirmation of a finding, and never a different assessment.

This only adds the extra list on evidence-only questions over existing sources.
Draft-linked and external runs use the same semantic findings without the
reserve. The default selector does not change. If an alternative is absent,
the report maintains its regular layout. Archived replay validates the exact
text, offsets, eligibility bounds and deduplication against saved citations;
selection replay reproduces the extra list with the same model.

The paired tests require identical primary findings and citations. They
separately count whether a quote in the reserve reaches an annotated paragraph
that the primary findings did not reach, using fixed 30/80, a newly sealed
30 distinct from eight previous fresh cohorts, and original archive regressions.
Do not count those as gains in the primary ranking or scientific accuracy.
