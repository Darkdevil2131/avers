# Disposable local generation rehearsal

Run the configured ARES generative reasoner on a [real CC BY pervious-concrete
study](https://doi.org/10.3390/ma16155222), through the authenticated API and
queue worker. This separate test does not use the claim-screening model, a
paid inference API, a hosted generation service, or existing project data.
It uses a disposable SQLite app, so a pass cannot satisfy PostgreSQL,
deployment isolation, rollback, or intended-host load checks.

Prepare the repository's locked dependencies and optional pinned reasoner
dependency on an isolated CPU environment. Use the pinned Qwen model verified
by `scripts/prepare_reasoner.py`; never substitute arbitrary weights to pass
the check. The command below also verifies the model file digest and exact
original archive before running.

```sh
curl --fail --location --max-time 60 \
  'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A10419802' \
  -o /tmp/ares-concrete.xml
python -m scripts.local_generation_rehearsal \
  --model /path/to/pinned-qwen.gguf --archive /tmp/ares-concrete.xml \
  --output /tmp/new-generation-rehearsal.json
```

A successful queue job alone does not pass. The script records each attempt's
model checksum, generation duration, and peak process memory. It separately
checks exact-source replay, original archive export, and an unrelated test
account's denial. A rejected, unavailable or abstaining reasoner, an
unverified attempt, or a fallback must not count as successful generation.
The test does not establish scientific validity or retain proposed text as
a scientific result. The real intended-host run still requires 30 distinct
queued model generations and the full host acceptance record.

## Separate PostgreSQL recovery rehearsal

On merged base `a4ae22f5a3f1fa53669cd32aa55ee778dae62664`, a private disposable
PostgreSQL 16.2 cluster (temporary pinned `pgserver==0.1.4` wheel binaries,
loopback only) ran all eight existing PostgreSQL tests successfully. Real
CC BY PMC10419802 evidence was queued and processed with separate application
and worker database roles. This database job was deliberately **evidence-only**.

In the packaged command below, a native custom-format `pg_dump` (184,762 bytes; SHA-256
`be95809750a597e1d1ae0c08957165f4a56bcc9fe54c56fc4b7713ba6cc34013`)
restored in about 132 ms to a separately initialized cluster via
`pg_restore --exit-on-error`. Exact original archive bytes and replay hashes
matched, the report PDF downloaded, and a different tenant was denied the
report and original source before and after restore. Both temporary clusters
were stopped and their data directories deleted.

Reproduce without an existing database URL:

```sh
python -m scripts.postgres_recovery_rehearsal \
  --postgres-bin /path/to/postgresql/bin --archive /tmp/ares-concrete.xml
```

This is a real local PostgreSQL rehearsal, not proof of production plan,
retention, sustained generation, real host cost, or application rollback.
The model and database rehearsals must not be combined into a claim that
generation was proved on a PostgreSQL production deployment.

## Observed local generation

The first run with the default two threads returned a valid queued report but
the real generative reasoner exceeded its existing time budget. That run did
not pass. A separate run with `ARES_REASONER_CPU_THREADS=4` completed one
verified generation with the pinned model: **37.497 seconds** measured by the
reasoner and **2,025,300 KiB** peak process RSS. It retained a candidate for
review, preserved exact source and replay provenance, and left the scientific
assessment inconclusive. Both runs used the same real archive and no model API.

This was not a controlled scaling benchmark and does not establish that four
threads will pass on another CPU. The default remains two, the allowed operator
range is one to four, and the existing time budget is unchanged. Configure the
override only on a worker with verified CPU and memory headroom; the measured
model process alone needed about 1.93 GiB in this run.
