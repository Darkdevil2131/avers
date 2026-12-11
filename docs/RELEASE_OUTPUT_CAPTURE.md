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

## Capture already-queued runs without manually copying reports

On the computer that hosts the private ARES evaluation service, use the
read-only helper below. It does not create jobs or read adjudications.
Queue and finish the runs through the normal authenticated ARES API first.
For each case, store its `case_id`, `project_id` and `run_id` in a sorted
`assignments.jsonl`; include the frozen `corpus_sha256` for provided-corpus
cases. The custodian records the assignment digest before capture. The
manifest is a custody record, not an independent proof of corpus contents.

Set `ARES_CAPTURE_BEARER` privately in the environment of the local process.
Never put it in a manifest, command argument, report, or commit. The CLI
only accepts an explicit loopback address and port, and does not follow
redirects or use proxies. Use a new private output directory.

If a capture read returns HTTP 429 (rate limited) or HTTP 503 (temporarily
unavailable) with a valid `Retry-After` of at most two minutes, the client
waits and retries the same authenticated GET. It retries at most twice
per read and sleeps at most 30 minutes across the entire batch. Other
failures are not retried. Exhausting either limit aborts capture without
publishing a partial bundle. This does not change the API's admission,
authentication, or project access rules.

```sh
python -m scripts.capture_release_runs \
  --api http://127.0.0.1:8000 \
  --inputs /path/to/locked/inputs.jsonl --inputs-sha256 "$FROZEN_INPUTS_SHA256" \
  --assignments /path/to/assignments.jsonl --assignments-sha256 "$ASSIGNMENTS_SHA256" \
  --extractor-revision "$PINNED_EXTRACTOR_REVISION" \
  --screen-model-sha256 "$PINNED_SCREEN_MODEL_SHA256" \
  --output /path/to/new/private-capture
```

Only supply the model pin when the run configuration calls for a saved
screening model; when no automated screen exists the exporter records a
failed stance, not a correct abstention. The capture uses the backend's
completed report event timestamp, so a late result cannot be made timely
by recording an earlier capture time. A wrong case, nonterminal job,
changed review context, mismatched model, or corrupt original aborts the
capture before the output directory is published. Terminal failures are
recorded without fabricated reports. It preserves the exact report and
replay bytes, downloads only records designated as open originals by the
API, and stores authorized source bytes and replay text under their
checksums. Captures are private: even an open source can appear next to
an unpublished draft, reviewer assessment, or private resource identifier.

Use the printed digest as `RUN_CAPTURES_SHA256`. Pass the new directory
as `--capture-dir`, its `archives/` as `--archives`, and its
`captures.jsonl` as `--captures` to the exporter above. Keep it private.
The command is a custody and provenance step, not a scientific score.
