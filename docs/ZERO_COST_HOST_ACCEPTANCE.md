# ₹0 intended-host acceptance

**Open: no authorized intended host has been verified or deployed.** Do not
create an account, start a trial, apply credits, provision, upgrade or publish.
Disposable CI and a development computer do not prove an intended host.

As checked on 4 December 2026, [Render Free](https://render.com/docs/free)
has no persistent disk, its free PostgreSQL database expires after 30 days,
and its [background workers](https://render.com/docs/migrate-from-heroku#background-workers)
require paid compute. [OCI Always Free A1](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
is a candidate, not a guarantee: the published limits are 1,500 OCPU-hours
and 9,000 GB-hours per month (2 OCPUs and 12 GB RAM for continuous use),
home-region capacity is not assured, and idle instances may be reclaimed.
[Railway Free](https://docs.railway.com/pricing/free-plan) is not evidence
of viability either: it caps each service at 0.5 GB RAM, offers one 0.5 GB
volume, and can stop services when its monthly usage allowance is exhausted.
The [pinned Qwen model](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/main)
alone is about 1.12 GB on disk, before any worker overhead or database data.
An old or removed deployment is not an eligible running host. Verify exact
eligibility, available architecture and resources, primary and backup
storage, retention, and no-trial zero cost on an already authorized account
before running the following checklist.

1. Pin the app/image/model digests, host architecture, CPU/RAM and storage.
   Verify `llama-cpp-python==0.3.36` builds and imports for that host. Plain
   Compose does not enable the optional reasoner: use an isolated, versioned
   Compose override setting `services.worker.build.args.WITH_REASONER` to
   `"1"`. Verify the pinned model SHA-256 and worker-readable path before
   running. Keep the worker and database private. Check that the worker
   starts on the host architecture, imports the optional runtime, and sees
   the correct file from its own mount and UID; a health response or a
   configured path does not prove that the model loads. Do not use an
   external model API to pass the check.
2. Run `scripts/compose_check.py`, `scripts/compose_browser_check.py`, and
   `tests/test_postgres.py` with disposable app/worker roles and test users.
   Keep exact records of original/PDF download, outsider denial, per-tenant
   access, and persistence after restarting the app and worker. Never
   point test fixtures at user data.
3. Run `scripts/inference_soak_check.py --mode investigate --corpus qasper --users 30 --rounds 1 --output <new-json>`
   with the verified local model and LangGraph. Require all 30 queued jobs
   to return real model inference with citation integrity and no fallback.
   This script uses SQLite. Also run equivalent jobs through the actual host's
   PostgreSQL-backed API and worker. Record server-side queue and completion timestamps, elapsed times, queue latency,
   CPU, memory, peak disk use, and each job's generation/fallback status.
   An evidence-only report, available text, or a green SQLite run does not
   substitute for actual hosted PostgreSQL/worker inference.
4. Make a checksummed PostgreSQL backup, restore into a separate disposable
   database, and verify app/worker roles, source and report hashes, and
   outsider denial on the restored copy. Record retention and elapsed actual
   recovery. Take the backup and restore pattern from `.github/workflows/checks.yml`.
5. Rehearse rollback to a prior compatible image/configuration on an
   isolated restored copy. Verify jobs, isolation, persistence and rollback
   duration. Do not assume migrations are reversible. Reconfirm zero spend,
   capacity, durable retention, and recovery after suspension or reclamation.

## Acceptance record

Set pilot latency, recovery-time, and acceptable data-loss limits before
running the tests. Keep a dated, sanitized record for the same candidate
host, deployment and model digest:

| Check | Required evidence |
| --- | --- |
| Eligibility | Plan/region, architecture and quotas; no trial or paid resources; actual usage and cost over the measured interval. |
| Live workflow and isolation | Authenticated test-user browser flow and two distinct test tenants; original/report downloads; unauthorized access denied before and after restore. |
| Local inference | 30/30 real queued generations on the hosted worker, a provable 30-caller overlap, model checksum, completion/latency and resource measurements; no hidden fallback. |
| Durable recovery | Backup hash and retention; successful restore into a different database; verified source/report/archive contents, isolation, measured recovery time and data loss. |
| Rollback | Known-compatible previous image and configuration, including database-schema compatibility; repeat workload and isolation; measured rollback time. |

Keep provider IDs, credentials, database URLs, private material, and raw
tenant logs out of public artifacts. Record failed and skipped checks
separately. An architecture check, green GitHub tests, or a provider plan
page cannot substitute for this host evidence.

## Check a sanitized measurement packet offline

`scripts/check_intended_host.py` is a read-only consistency check. It
does not contact the provider or the app, change anything, authenticate
evidence, or certify production. It rejects incomplete records rather
than promoting a development/CI run. Prepare the packet only after the
authorized intended host actually runs, and have a custodian compare
receipts against the account, deployment, worker logs, and recovery
evidence. No host has passed this checklist at this writing.

1. Freeze a plan **before** measurement and record its SHA-256 separately.
   It contains `schema: "ares-intended-host-v2"`,
   `target_kind: "intended_host"`, a sanitized `host_alias`,
   `app_sha256`, `model_sha256`, ISO-offset `frozen_at`, and integer
   `limits`: `max_submission_spread_ms`, `max_queue_ms`, `max_inference_ms`, `max_restore_ms`,
   `max_rollback_ms`, `max_data_loss_seconds`, and
   `min_backup_retention_seconds`.
2. The measured record repeats the schema, kind, alias, app/model hashes,
   binds `plan_sha256`, and records ISO-offset `measured_from` and
   `measured_to`. It has these measured sections:

   | Section | Required fields |
   | --- | --- |
   | `cost` | `plan_eligible`, `paid_or_trial`, `budget_stop_verified`, `architecture_verified`, `charged_minor_units`, `currency` |
   | `resources` | `memory_peak_bytes`, `memory_limit_bytes`, `disk_peak_bytes`, `disk_limit_bytes`, `peak_cpu_millicores`, `cpu_limit_millicores`, `worker_private`, `database_private`, `db_backend` |
   | `workload` | `verified_real_public_sources`, `authenticated_test_callers_verified`, `mode`, `jobs`; each of 30 different jobs has `job_alias`, unique authenticated `caller_alias`, `state`, `local_inference_status`, `fallback`, `source_citations_verified`, `queued_at`, `completed_at`, `queue_ms`, `generation_ms` |
   | `isolation` | `distinct_test_tenants`, `authenticated_browser`, `outsider_denied_before_and_after_restore`, `artifact_downloads_checked` |
   | `recovery` | `backup_sha256`, `separate_restore_target`, `backup_digest_verified`, `roles_and_artifacts_verified`, `backup_retention_seconds`, `restore_ms`, `data_loss_seconds` |
   | `rollback` | `previous_app_sha256`, `isolated_restore_copy`, `schema_compatible`, `workload_and_isolation_rechecked`, `rollback_ms` |

3. Each section supplies `receipt_sha256` of a separately kept sanitized
   receipt file named `<sha256>.json`. A receipt contains `kind` set to
   its section, the same `host_alias`, `app_sha256`, and `plan_sha256`,
   an ISO-offset `observed_at` inside the recorded measurement window,
   and the section's measured fields as a `measurement` object without
   `receipt_sha256`. Save the record hash separately after measurement.

```sh
python -m scripts.check_intended_host \
  --plan /private/plan.json --plan-sha256 "$RECORDED_PLAN_SHA256" \
  --record /private/record.json --record-sha256 "$RECORDED_RECORD_SHA256" \
  --receipts /private/receipts
```

A match proves only that the submitted record, receipts and precommitted
limits agree structurally and that their bytes match the recorded hashes.
It does not make a short cost observation a permanent price guarantee,
prove that the signer ran the checks, or authenticate any cited source,
archive, backup, model, image or provider. Keep all evidence private until
sanitized and separately reviewed; do not switch on billing to run this check.

For a normalized workload receipt, record `local_inference_status: "generated"`
only when the actual worker report has `reasoner.status: "completed"` and
its pinned-model attempt record verifies that a generation occurred with
no fallback. A completed queue job, configured model path, or retained
candidate count is not enough on its own. Preserve the private original
workload export so the normalized receipt can be audited.


In v2, use ISO-offset times from the same host's recorded enqueue and report
completion events. Assign a different sanitized caller alias to each
authenticated test principal; independently verify the mapping against private
server-side authorization records without publishing identifiers or credentials.
Require all 30 jobs to have been accepted before any finished, their enqueue
spread to stay within the frozen plan, and each elapsed time to be at least its
combined queue and generation time. This tests
concurrently outstanding jobs, not 30 workers generating at the same instant.
A count-only v1 packet cannot prove this condition; do not backfill timestamps
from guesses or reconstruct a burst that did not happen.
