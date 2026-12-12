# Frozen scientific release evaluation

**Status: open.** The public SciFact, astronomy, and materials cases are
development evidence. No expert-reviewed release cohort has passed.

## Freeze before running the system

An independent curator locks sample size, domain and stance counts, inclusion
rules, top-k limits, scoring, and failure handling before anyone sees ARES
output. Two qualified reviewers label each case independently and an
adjudicator resolves disagreements. Record agreements, changes and reviewer
qualifications. Check for overlap against training, tuning, and development
by canonical study IDs, duplicates, and underlying evidence clusters such
as shared transit observations, clinical cohorts, or experiments.

Archive only source snapshots whose terms allow reuse; otherwise link to the
original and record how reviewers verified it. Hash the exact UTF-8 bytes
of each sorted, versioned manifest and preserve a read-only copy.

Use the [private review and adjudication handoff](INDEPENDENT_REVIEW_HANDOFF.md)
to distribute separate blind packets and export only explicitly adjudicated
decisions. Do not commit packets, reviewer identities, or unreleased labels.

## Manifest and run records

- **inputs.jsonl:** case ID, domain (`space`, `medicine`, `technology`), claim,
  allowed context, and run mode (`discovery` or `provided_corpus`). For
  discovery, the worker gets no target IDs or imported target studies.
  Record corpus hashes separately for provided-corpus runs.
- **gold.jsonl (curator and offline scorer only):** case ID, stance
  (`support`, `contradiction`, `insufficient`), required context, independent
  reviewer and adjudication IDs, and gold rationale spans. Each span
  includes direction, canonical study and observation-cluster IDs, source
  URL, source archive hash, extracted-text hash, extractor revision, reuse
  status, passage locator, and original zero-based Unicode code-point
  offsets (end exclusive). An insufficient case records the actual evidence
  gap or mismatch; failure to find something is not gold contradiction.
- **run.json and outputs.jsonl:** input/gold manifest hashes, code SHA,
  model digests, config, fixed cutoff, scoring revision, run ID, immutable
  per-case output and explicit timeout/failure records. Withhold the
  gold manifest from the worker and score offline after locking all
  reports. If results are inspected and used for tuning, use a new
  held-out cohort for the next acceptance claim.

## Release decision

For each domain, report evidence-eligible case counts and first/any exact-span
numerators. A hit requires the correct source and a complete relevant
annotated span at its original location; partial or identical text elsewhere
does not count. Failed, late and empty outputs are misses. Insufficient cases
with no annotated rationale are counted separately.

Publish case-level stages, the full confusion matrix, denominators,
abstentions, false contradictions, and uncertainty intervals. Compute
macro-F1 as the mean of support and contradiction F1. Abstaining on
directional gold is a false negative; taking a direction on insufficient
gold is a false positive for that direction. Report failures separately and
do not count them as correct abstentions. Require both directional classes
in each domain.

The gate requires **at least 85% first correct match, 90% any correct match,
and 0.85 contradiction macro-F1 in each launch domain**. A pooled score cannot
substitute for a missed domain. No expert sign-off or unverified run means
the gate stays open.

## Run the offline scorer

The curator records the SHA-256 of the exact `freeze.json` bytes
independently before the worker runs. The freeze file records
`frozen_at`, `top_k`, `inputs_sha256` and `gold_sha256`. The run
repeats that digest as `freeze_sha256`, with `run_id`, `started_at`,
`cutoff_at`, and `outputs_sha256`. Use ISO 8601 timestamps with an
explicit UTC offset. All three JSONL manifests are sorted by string
`case_id`; include `domain` and `run_mode` in inputs. The run custodian
locks the output digest before gold is opened and keeps the original
separate from the scorer. Paths and digests do not authenticate custody.

Each gold row supplies `stance` and `spans`. Worker output rows supply
`status` (completed, failed, timeout or cancelled); for completed rows
give `completed_at`, `stance` and ordered `findings`. An explicit
abstention without findings requires a nonempty `evidence_gap`; an
empty or missing result, or one arriving after the cutoff, is a failure.

Spans and findings use `canonical_study_id`, `source_url`,
`source_archive_sha256`, `extracted_text_sha256`, `extractor_revision`,
`start_offset` and `end_offset`. A finding also needs its verbatim
`quote`. Provide the exact extracted UTF-8 text, without any additional
newline, as `<extracted_text_sha256>.txt` in the local snapshot directory.
Use only snapshots the offline reviewers are authorized to access
locally; this command does not fetch, copy or publish source text.

```sh
python scripts/score_release_evaluation.py /path/to/locked-run \
  --snapshots /path/to/authorized-text-snapshots \
  --freeze-sha256 "$CURATOR_RECORDED_FREEZE_SHA256" \
  --output /path/to/new-score.json
```

The scorer records per-case first/any hits and failures, per-domain and
per-mode counts, Wilson intervals for evidence recall, and direction
confusion and macro-F1. It does not validate qualifications, curator
custody, annotation independence, dataset size, or the archive provenance
underlying extracted text. Numeric thresholds alone do not grant release
acceptance. Publish expert sign-off and the separately specified uncertainty
analysis only after actual independent evaluation; do not expose locked
gold or use it to tune the system.

## Check the cohort before giving inputs to the worker

From a **private curator workspace** run the structural preflight before the
worker sees the cohort. In addition to the scorer's files and fields, supply:

- In `freeze.json`: SHA-256 values for `development.jsonl` as
  `development_sha256` and `reviewers.json` as `reviewers_sha256`, and a
  preregistered `minimum_cases_per_domain_and_stance`. The preflight checks
  this minimum against connected evidence lineages in each domain/stance.
  Shared identifiers, archive hashes, text hashes, or observation clusters
  cannot inflate the count, even when repeated cases are renamed. The curator must
  justify sample size separately.
- `development.jsonl`: rows sorted by their unique `case_id`. Inventory
  training, tuning, and development materials with `canonical_study_id`,
  `observation_cluster_id`, `source_archive_sha256` and
  `extracted_text_sha256`. Also retain the direct DOI or PMC/Europe PMC
  article `source_url` when known. A recognized article locator contributes
  the normalized publication identity to overlap and lineage checks even
  when the primary ID, archive hash and text hash differ. This is a
  conservative exclusion rule, not name or citation matching. Record
  remaining aliases and shared observations with the curator; no program
  can infer an undeclared study or cohort relationship.
- `reviewers.json`: a private dictionary keyed by reviewer ID with
  `domains` and a nonempty `qualification` declaration. Each gold row
  names two distinct `reviewer_ids`, an `independent_stances` dictionary
  with their recorded decisions, a distinct `adjudicator_id`, unique
  `adjudication_id`, and `observation_cluster_id`. Insufficient rows
  need a nonempty `evidence_gap`.
- Each span: exact `quote`, `observation_cluster_id`, `passage_locator`,
  and `reuse_status: "open_reuse"`; save the authorized original bytes
  under `<source_archive_sha256>.archive`. The preflight verifies the
  original and extracted bytes and quote offsets independently. It does
  not rerun the extractor. Link-only sources are not eligible for this
  strict exact-span preflight until an authorized snapshot is available.
- Each case: use a nonempty `claim`; discovery cases must not supply
  target study IDs or corpus hashes, while a provided-corpus case must
  supply a `corpus_sha256` from the adjacent corpus custody records.
  Review the full discovery input manually for indirect answer leakage.

```sh
python -m scripts.check_release_freeze /path/to/private-freeze \
  --snapshots /path/to/authorized-text-snapshots \
  --archives /path/to/authorized-originals \
  --freeze-sha256 "$CURATOR_RECORDED_FREEZE_SHA256"
```

A structural pass means the supplied records meet these machine-checkable
prerequisites. It does not certify labels, independent participation,
reviewer credentials, legal permissions, or scientific performance.
Do not send the curator workspace or gold labels to the worker. This
repository still has **no qualified frozen three-domain cohort** and no
independent scientific release score.
