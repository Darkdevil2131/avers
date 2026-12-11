# Selective passage recovery on real papers

This evaluation continues the passage trace from PR #113. In the original
110-question workload, five of seven passages absent from the baseline
candidate pool appeared in the dense top five before its similarity cutoff.
The broader lexical second pass hurt on newly sealed papers. Do not deploy
it or duplicate the result pool.

## Preregistered policy

The new evaluator-only arm runs the same authenticated API and LangGraph
worker, with the same fitted evidence selector. When the original hybrid
result returns fewer than six passages, sample at most the first five
positions of the pre-threshold dense ordering. From the same authorized,
already represented source snapshot only, append up to two nonoverlapping
original windows. Preserve the entire original citation prefix. Do not
act on a multi-source or unverified-source baseline, or a lexical fallback.
No independent study is implied by an additional window from the same paper.

The evaluator compares exact citation coordinates and hashes between arms;
when no windows are added, findings must be identical. It enforces the
eight-citation/three-finding ceilings and requires unchanged per-case
baselines on the fixed 30 and 80. It checks offsets against the supplied
paper, not generated wording. There is no new application setting.

The [sealed 30-paper manifest](sparse-dense-fresh-cohort.json) excludes the
fixed 110 and the three previously used additional 30-paper test cohorts.
The 40 official development cases are reported separately. Model, corpus,
question and source-text hashes are recorded. Labels are scored after the
report returns, never sent to the worker. These are real NLP publications
already provided to the worker, not scientific verdicts or live discovery.
The supplementary original-archive checks use Webb, concrete curing and
adult step-count sources with original bytes and inconclusive assessments.

## Reproduce

Use the prepared local models and checksum-verified dataset described in
[the semantic evaluation](SEMANTIC_EVIDENCE.md). Arguments must point to
new output files. The fixed 30 stays in one authenticated shared-queue run.

```sh
python -m scripts.evaluate_semantic_evidence target /tmp/sparse-target.json --comparison sparse
python -m scripts.evaluate_semantic_evidence other /tmp/sparse-other.json --comparison sparse --workers 2
python -m scripts.evaluate_semantic_evidence sparse-fresh /tmp/sparse-fresh.json --comparison sparse --manifest docs/sparse-dense-fresh-cohort.json
python -m scripts.evaluate_semantic_evidence dev /tmp/sparse-dev.json --comparison sparse --train-dev-archive /path/to/qasper-train-dev-v0.3.tgz
python -m scripts.evaluate_semantic_originals /path/to/permitted/archives /tmp/sparse-originals.json --sparse
```

Do not promote a result that harms untouched performance, even if it
recovers some referenced development passages. A match shows an
annotated location, not scientific accuracy or deployment readiness.

## Result: modest gain; keep the serving default

The [real-paper GitHub workflow](https://github.com/Darkdevil2131/avers/actions/runs/48726337127)
reproduced the fixed baselines and scored the previously unused 30-paper
cohort. The official development row is from the local authenticated
worker replay.

| Cohort | Annotated passage found, before → after | First finding, before → after | Any of three, before → after |
| --- | ---: | ---: | ---: |
| Official development 40 | 34 → 35 | 14 → 14 | 20 → 21 |
| Fixed 30, shared queue | 29 → 30 | 10 → 10 | 20 → 20 |
| Fixed 80, separate projects | 71 → 73 | 22 → 22 | 49 → 50 |
| Newly sealed 30 | 28 → 29 | 13 → 13 | 19 → 20 |

The fixed sets recovered three of ten missing annotated passages with no
lost citation coverage. However, even appending rather than replacing
windows can change sentence selection: the fixed 30 gained one and lost
one previously correct any-match. The newly sealed set gained one
any-match and lost none, but its first match was exchanged on two cases
(one gain, one loss). The absolute difference is small; it is not a
reason to change the production default.

Both arms preserved exact checks, archive provenance, replay, and PDF
bytes for the three real supplied originals. Each of these three reports
already had eight citations, so they establish the fallback guard
did not disturb those cases, not new sparse retrieval across all domains.

Keep the selective arm in evaluation. Before a serving change, improve
how the selector decides whether a recovered passage should displace a
previously correct finding. Recheck with independently labeled cases as
well as the existing regression sets.

The [paired receipt](sparse-dense-results-2026-12-11.json) records all
180 questions. The fallback added windows on 35 questions and left the
other 145 reports' exact selected spans unchanged. Across the fixed 110,
two of the newly retrieved passages produced matching final findings;
the third entered the report but did not reach the final three. The
development and newly sealed cohorts each added one further matching
passage; both reached the final findings. The three GitHub real-paper
cohorts matched the local aggregate counts exactly.
