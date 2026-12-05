# Independent ARES scientific review: curator handoff

**This is a private workflow, not scientific sign-off.** No reviewer
or gold label is supplied by the repo and running the commands does not
verify qualifications, independence, licensing, or scientific truth.

## Assign the roles

A curator not involved in developing or tuning ARES owns the cohort and
checks conflict disclosures, qualifications, sample size, and evidence
lineage against the training and development registry. For each launch
domain, the curator confirms two independent reviewers and a third distinct
qualified adjudicator. Someone may serve in different domains only where
qualified and independent. Use stable private person IDs and manually checked
credential references; do not publish names, contact details or credentials.
A reviewer must not have worked on the evaluated build, labelled training
examples for it, or seen a case's ARES output or peer answer before submitting.
Use benign medicine research measurement and methods cases; exclude patient-
specific information, individual treatment, and content with dual-use risk.

## Keep the views separate

- **Worker:** receives the locked evaluation input manifest only. No reference
  package, reviewer identity, candidate source ID, decision or gold label goes
  to the worker. A provided-corpus worker gets only its separately preregistered
  authorized corpus, never the target list or annotations.
- **First/second reviewer:** each sees only their own generated packet and the
  authorized primary-source materials. They do not see the other packet,
  other reviewer identity, development labels, run output, or results. Use
  separate access-scoped delivery and submit labeled forms privately.
- **Adjudicator:** after both submissions are locked, sees the blinded case,
  approved source references and anonymized assessments together, but never
  ARES outputs. Records a separate decision and explicit rationale for each
  case, including agreement cases, rather than copying a default or ignoring
  a disagreement.
- **Offline custodian:** retains raw submission hashes, qualification/conflict
  records and provenance; freezes exact bytes before the worker starts. Do not
  place private packets, ledgers, archives or independent gold in GitHub.

## Prepare

Use the normal frozen `inputs.jsonl` schema, with sorted unique `case_id`
and `allowed_context` as plain text if present. A separate sorted
`sources.jsonl` maps each `case_id` to its curator-assigned
`observation_cluster_id` and a `references` array without proposed labels.
Every reference has a local `source_ref`, canonical study ID, observation
cluster ID, HTTPS primary-source URL, exact archive and extracted-text hashes,
extractor revision and `reuse_status: "open_reuse"`. Save actual authorized
native bytes as `<source_archive_sha256>.archive` and extracted UTF-8 text as
`<extracted_text_sha256>.txt`. Do not use demo fixtures as science. References
marked open must have been manually checked for lawful reuse. Existing archive
and extracted file hashes are checked before generating packets.

`roster.json` maps each domain to roles `first`, `second`, and
`adjudicator`. Each entry is a private object with a pseudonymous
`person_id`, `qualification`, `credential_check_id`, and
`independent_of_development: true` after checking. A completed roster is not
a substitute for checking the real people or their qualifications.

```sh
python -m scripts.curate_release_reviews prepare \
  --inputs "$INPUTS" --inputs-sha256 "$INPUT_SHA" \
  --sources "$PRIVATE_SOURCES" --sources-sha256 "$SOURCE_SHA" \
  --roster "$PRIVATE_ROSTER" --roster-sha256 "$ROSTER_SHA" \
  --snapshots "$AUTHORIZED_TEXTS" --archives "$AUTHORIZED_ARCHIVES" \
  --output "$NEW_PRIVATE_PACKET_DIR"
```

Only deliver the assigned `DOMAIN-first.json` or `DOMAIN-second.json` to each
reviewer. Never distribute the directory or its `PRIVATE-ledger.json`.
Case IDs and ordering differ across reviewer slots; identities live in the
private ledger. Adjudication cannot start before both complete forms exist.

## Capture and adjudicate

Each reviewer privately returns `DOMAIN-first.json` or `DOMAIN-second.json`
in a **separate submissions directory**, not over the original packet. The
response has `packet_id`, `packet_sha256`, their assigned `person_id`,
`submitted_at` (ISO 8601 with offset),
`no_ares_or_peer_outputs_seen: true`, and `cases`. Each case returns exactly
one `review_case_id`, `stance` (`support`, `contradiction`, or
`insufficient`), `reason`, `spans`, and a nonempty `evidence_gap` if
insufficient. A directional decision requires at least one exact span.
A span has `source_ref`, a precise locator such as section/page/table and
row/column, `start_offset`, `end_offset`, and verbatim `quote`. Use zero-
based Unicode code-point offsets, end exclusive, in the authorized text.
If no reference was approved for the intended conclusion, pause the case
and let the curator amend and restart both independent reviews. Never add
an untracked source or substitute a nearby observation.

Lock both response bytes before opening them together. A private
`submission-index.json` maps each domain to the exact response SHA-256
values under `first` and `second`. Hash that index independently.

```sh
python -m scripts.curate_release_reviews adjudicate \
  --ledger "$PACKETS/PRIVATE-ledger.json" --ledger-sha256 "$LEDGER_SHA" \
  --submissions "$PRIVATE_REVIEW_RETURNS" --submission-index "$REVIEW_INDEX" \
  --submission-index-sha256 "$REVIEW_INDEX_SHA" --snapshots "$AUTHORIZED_TEXTS" \
  --output "$NEW_PRIVATE_ADJUDICATION_DIR"
```

Only deliver the relevant `DOMAIN.json` to the assigned adjudicator, not
the private adjudication ledger. The adjudicator returns `DOMAIN.json`
with `packet_id`, `packet_sha256`, their assigned `person_id`,
`submitted_at`, `no_ares_outputs_seen: true`, and `cases`. Use the same
stance, rationale and span fields, but use `case_id` and a unique
`adjudication_id` for each case. In disagreement cases state what evidence or
scope difference resolves it; otherwise explain the remaining insufficiency.
A separate private index now maps each domain directly to its adjudication
response hash.

```sh
python -m scripts.curate_release_reviews finalize \
  --ledger "$PACKETS/PRIVATE-ledger.json" --ledger-sha256 "$LEDGER_SHA" \
  --adjudication-ledger "$ADJUDICATION/PRIVATE-adjudication-ledger.json" \
  --adjudication-ledger-sha256 "$ADJUDICATION_LEDGER_SHA" \
  --submissions "$PRIVATE_ADJUDICATION_RETURNS" --submission-index "$ADJUDICATION_INDEX" \
  --submission-index-sha256 "$ADJUDICATION_INDEX_SHA" --snapshots "$AUTHORIZED_TEXTS" \
  --output "$NEW_PRIVATE_FREEZE_ARTIFACTS"
```

This creates private `gold.jsonl` and `reviewers.json` for the
[frozen cohort protocol](FROZEN_RELEASE_EVALUATION.md). Those files are not a
complete release cohort. Lock cohort counts, input/gold/reviewer/development
hashes, confidence intervals, and automated run policy with the curator.
Run the overlap and provenance preflight; after real runs, score all eligible
cases, compare directional errors and abstentions by domain, and have the
independent panel review the final report. If no qualified humans are
available yet, stop at this handoff; do not generate assignments or invent a roster or label.
