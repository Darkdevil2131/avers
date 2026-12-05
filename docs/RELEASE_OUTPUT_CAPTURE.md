# Capture automated ARES release outputs offline

This is the handoff from an actual queued ARES run to the
[frozen cohort scorer](FROZEN_RELEASE_EVALUATION.md). It does not start
jobs, open gold labels or establish scientific quality.

Before the run, preregister the product configuration, code and model
hashes, cutoff, the capture export policy `unanimous-explicit-screen-v1`
and a pinned extractor revision per run. Select a claim-linked ARES run
with an automated claim screen if measuring stance. Save the
authenticated `report` and `replay.json` responses after completion as
`CASE.report.json` and `CASE.replay.json`. Preserve the approved original
archive bytes used by the API under `<source_archive_sha256>.archive`;
only source manifests marked `open_archive` qualify. Also retain the
authorized extracted snapshots as the scorer's hash-addressed text files.
Never send gold to the worker, publish captures by default, or retain
private or non-reusable articles as public evidence.

The run custodian writes a sorted `captures.jsonl`, one row per case.
Provide `case_id` and status (`completed`, `failed`, `timeout` or
`cancelled`). Completed rows also need the authentic saved `run_id`,
`completed_at` with a UTC offset, `report_sha256`, `replay_sha256` and
`extractor_revision`, plus `screen_model_sha256` for a recorded screen and
`corpus_sha256` in provided-corpus mode. Record the hash of the exact capture ledger bytes
before opening gold. Cases missing from the capture ledger are recorded
as failures. It cannot authenticate someone who created and signed off
on a fabricated ledger: the independent custodian is still required.

```sh
python -m scripts.export_release_outputs \
  --inputs /path/to/inputs.jsonl --inputs-sha256 "$FROZEN_INPUTS_SHA256" \
  --captures /path/to/captures.jsonl --captures-sha256 "$RUN_CAPTURES_SHA256" \
  --capture-dir /path/to/authorized-captures --archives /path/to/authorized-originals \
  --output /path/to/new/outputs.jsonl
```

The exporter prints the output SHA-256. Write it in the run record
and lock both before scoring against gold offline. The exporter verifies
matching API/run/replay identity, query, collection mode, source bytes,
verbatim spans and offsets. Verified findings retain production order.
Unverifiable original artifacts take a nonmatching slot rather than
promoting later findings to first place. Tampering and ledger mismatches
abort. It checks extracted bytes and original hash independently without
rerunning the pinned extractor.

It derives an evaluation-only stance from explicit product model outputs
with archive provenance: one direction is that direction, two directions
are inconclusive, and unresolved signals on a complete screen can be an
abstention. No verified prediction, skipped/model-failed screens, and no
direction after a partial or unavailable collection are stance failures.
A direction that exists on a verified span may still be scored when
collection is partial; the output exposes this flag separately.
`assessment`, reviewer verdicts, uncatalogued numbers and review suggestions
are never used as automated predictions. A valid passage can count
toward evidence retrieval if the screen itself failed; that cannot count
as a correct stance or correct abstention. These measurements are raw
software outputs, not clinical or scientific recommendations.
