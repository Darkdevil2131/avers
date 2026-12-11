# Joint sentence and local context experiment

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

## Measured development result

The 40-question official development run reproduced 14/40 first and 20/40
any matches for the incumbent semantic selector. The joint candidate also
returned 14/40 and 20/40, with no paired first/any gains or losses. Its
worker time increased from 194.35 to 242.38 seconds on this cloud workspace.
The fixed and fresh CI replays are recorded separately; no candidate has
been promoted. These timings include this workload and runtime conditions,
not a general performance guarantee.

## Acceptance status

- Verified: baseline backend suite, 475 passed / 9 skipped; frontend 41
  tests passed and production build completed in the cloud workspace.
- Verified: candidate software boundary tests, including the authenticated
  API/queue, exact offsets, invalid scores and exclusion of unverified text.
- Verified: separate official development replay; paired fixed/fresh CI
  measurements are being attached.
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
