# Joint sentence and local context experiment

This document records the PR #112 experiment. Its acceptance checklist is
historical: subsequent retrieval experiments are described in
[Lexical passage coverage](LEXICAL_PASSAGE_COVERAGE.md) and
[Sparse dense recall](SPARSE_DENSE_RECALL.md). The result receipt below was
completed before those later experiments and does not replace their results.

This review branch starts at `409b8f49747dbab2014dd1ceec941a0a370158c6`.
The serving default remains `scifact-study-v2`. The candidate is registered
only inside the isolated evaluator and removed on exit. No deployment or
scientific acceptance is implied.

## Predeclared experiment

`semantic-joint-context-v1` supplies the exact candidate sentence followed
by its bounded local context to the existing local cross-encoder. It keeps
the incumbent's 0.65 sentence / 0.35 contextual score weighting, candidate
eligibility, paragraph diversity, study diversity and three-finding cap.
The only changed ranking input is the contextual scoring string. Scoring
strings are never returned as evidence; findings retain original offsets.
There is no training, question-specific rule, known answer, or target ID
inside the candidate. No test labels determine its configuration.

Run the first 40 eligible official development papers before interpreting
the fixed 30 and 80 test replays. The frozen fresh cohort in
`joint-context-fresh-cohort.json` contains the next 30 eligible test papers
after excluding both the fixed 110 and the previous reserve experiment's
additional 30. Its input/text hashes and IDs were written before running
the new experiment. These are public provided-corpus NLP questions, not an
independently curated three-domain release cohort or a discovery test.

Report first and any exact annotated-paragraph matches, paired gains and
losses against `semantic-evidence-context-v1`, unmatched selections with
their denominator, worker and wall runtime, and every selected span's
coordinates and hash. An unmatched span is not automatically a false
scientific assertion: QASPER annotations are not exhaustive negative labels.
Paper availability is guaranteed by the provided-corpus design; missing
passages and eligible-but-unselected sentences are diagnosed separately.

The candidate must remain evaluator-only unless separate evidence shows
generalizable gains without material regressions. This PR does not fix
retrieval misses, raise the three-finding cap, or change scientific scoring.
It makes the ranking experiment reproducible and exposes its limitations.

## Commands

Use the repository's pinned Python requirements and prepared local model
snapshots. The official dataset archives are checksum-verified by the reader.

```sh
python -m pip install -r requirements.lock
export ARES_MODEL_CACHE=/tmp/ares-models HF_HOME=/tmp/ares-hf
export HF_HUB_DISABLE_XET=1 OPENBLAS_NUM_THREADS=1
python scripts/prepare_models.py
export HF_HUB_OFFLINE=1
python -m scripts.evaluate_semantic_evidence dev /tmp/joint-dev.json \
  --comparison joint --train-dev-archive /path/to/qasper-train-dev-v0.3.tgz --workers 2
python -m scripts.evaluate_semantic_evidence target /tmp/joint-target.json --comparison joint
python -m scripts.evaluate_semantic_evidence other /tmp/joint-other.json --comparison joint --workers 2
python -m scripts.evaluate_semantic_evidence fresh-papers /tmp/joint-fresh.json \
  --comparison joint --workers 2 --manifest docs/joint-context-fresh-cohort.json
python -m pytest -q
```

The target keeps 30 simultaneous authenticated submissions in one disposable
SQLite database. Worker execution is sequential there, as in the original
comparison. Other cohorts use disposable per-paper projects. This is not
30 concurrent inferences, PostgreSQL capacity, or intended-host acceptance.
Model/implementation hashes, code SHA, corpus hashes and timestamps are
recorded in each result. Workers receive only the question and uploaded
public source; labels remain in the evaluator. Failures abort the run and
cannot be counted as correct abstentions.

## Measured result: reject promotion

| Cohort | Existing semantic first / any | Joint first / any | First gains / losses | Any gains / losses |
| --- | ---: | ---: | ---: | ---: |
| Official development, 40 | 14/40 / 20/40 | 14/40 / 20/40 | 0 / 0 | 0 / 0 |
| Fixed 30 | 10/30 / 20/30 | 10/30 / 19/30 | 0 / 0 | 0 / 1 |
| Fixed separate 80 | 22/80 / 49/80 | 20/80 / 50/80 | 1 / 3 | 1 / 0 |
| Predeclared fresh 30 | 11/30 / 18/30 | 10/30 / 18/30 | 0 / 1 | 0 / 0 |

The production selector (`scifact-study-v2`) with the same hybrid retrieval
scored 7/30 first and 12/30 any, 16/80 and 28/80, and 4/30 and 11/30 on
the fresh cohort. This is not its older lexical configuration. The existing
semantic selector is also still opt-in.

All 110 historical semantic case results reproduced exactly, including
stage, paper/question identity and model/corpus hashes. The fixed baseline
still has 31 eligible-but-unselected misses and 10 retrieval misses. The
candidate changes those to 31 and 10 in total, exchanging one top-three
loss on the 30 for one gain on the 80. First-choice quality regresses.
The new 30 contains 4 baseline ranking misses and 8 retrieval misses.
No capture or eligibility failure appeared in these particular cohorts.

| Cohort | Existing / candidate unmatched selections | Existing / candidate aggregate worker seconds |
| --- | ---: | ---: |
| Fixed 30 | 62/90 / 63/90 | 55.29 / 65.81 |
| Separate 80 | 178/240 / 178/240 | 273.90 / 322.25 |
| Fresh 30 | 67/90 / 67/90 | 97.83 / 115.59 |

Unmatched means outside annotated paragraphs, not a qualified scientific
false-positive label. Runtime is workload-specific; wall times and all
selected offsets/hashes are retained in the [case-level receipt](joint-context-results-2026-12-11.json).
The development run also increased worker time from 194.35 to 242.38 seconds
in the cloud workspace. The candidate has no generalizable demonstrated
gain and must not become a serving option. These cohorts have now been
inspected; reuse is regression testing, not new untouched acceptance.

The receipt preserves the original [GitHub measurement run](https://github.com/Darkdevil2131/avers/actions/runs/48719323333).
Later commits add automatic historical reproduction checks and the same
known-original regression runner; they do not alter candidate scoring.
Current-head CI reruns all four cohorts plus the original-source checks.

## Acceptance status

- Verified: baseline backend suite, 475 passed / 9 skipped; frontend 41
  tests passed and production build completed in the cloud workspace.
- Verified: candidate software boundary tests, including the authenticated
  API/queue, exact offsets, invalid scores and exclusion of unverified text.
- Verified: official development and fixed/fresh paired measurements;
  exact 110-case historical baseline reproduction.
- Failed: candidate promotion criterion, due to the measured regressions.
- Verified: first PR revision passed PostgreSQL isolation, backup restore,
  authenticated browser/queued-worker checks, container and core PR gate.
- Verified: 484 backend tests passed / 9 skipped in the cloud workspace;
  skipped PostgreSQL tests are exercised separately in CI.
- Verified: both selectors preserve 3/3 known-original **citation-level**
  evidence checks, original PDF bytes and replay (Webb, curing table, adult
  step counts). This does not establish fresh discovery or broader accuracy.
- Not Run: new no-paper-ID discovery cases, broader negative-control
  scientific evaluation and bounded retrieval variants. These remain
  separate work; the ranking candidate cannot recover absent passages.
- Blocked: independent qualified reviewers and an authorized permanent
  zero-cost intended host. No provisioning, merge or deployment is authorized.

Reproduce the original-source citation checks after obtaining the three
licensed PMC XML snapshots named `PMC11424479.xml`, `PMC11277989.xml`, and
`PMC6329418.xml` (the CI job contains the exact official URLs):

```sh
python -m scripts.evaluate_semantic_originals /path/to/authorized-archives /tmp/joint-originals.json
```

Independent stance macro-F1, false contradictions, citation acceptance by
qualified reviewers, whole-draft recall, real 30-job PostgreSQL inference
capacity, and intended-host recovery remain unverified. Green CI does not
close any of those gates.
