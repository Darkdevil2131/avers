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
