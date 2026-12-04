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
   PostgreSQL-backed API and worker. Record elapsed times, queue latency,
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
| Local inference | 30/30 real queued generations on the hosted worker, model checksum, completion/latency and resource measurements; no hidden fallback. |
| Durable recovery | Backup hash and retention; successful restore into a different database; verified source/report/archive contents, isolation, measured recovery time and data loss. |
| Rollback | Known-compatible previous image and configuration, including database-schema compatibility; repeat workload and isolation; measured rollback time. |

Keep provider IDs, credentials, database URLs, private material, and raw
tenant logs out of public artifacts. Record failed and skipped checks
separately. An architecture check, green GitHub tests, or a provider plan
page cannot substitute for this host evidence.
