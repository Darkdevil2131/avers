"""Check sanitized ARES intended-host acceptance records offline; never deploy."""

import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

SCHEMA = "ares-intended-host-v2"
MODEL_SHA256 = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
HASH = re.compile(r"[0-9a-f]{64}")
MAX_JSON = 1_000_000
JOBS = 30


def fail(message):
    raise ValueError(message)


def require(test, message):
    if not test:
        fail(message)


def sha(value):
    require(isinstance(value, str) and HASH.fullmatch(value), "invalid SHA-256")
    return value


def whole(value, label, *, minimum=0):
    require(type(value) is int and value >= minimum, label + " must be an integer at least " + str(minimum))
    return value


def instant(value):
    dt = datetime.fromisoformat(value)
    require(dt.utcoffset() is not None, "record timestamps need a timezone offset")
    return dt


def read_locked(path, expected):
    with path.open("rb") as handle:
        raw = handle.read(MAX_JSON + 1)
    require(len(raw) <= MAX_JSON, "oversize JSON record")
    require(hashlib.sha256(raw).hexdigest() == sha(expected), "record SHA-256 mismatch")
    return json.loads(raw)


def proof(directory, kind, record):
    # Hash-addressed sanitized receipts; no links, arbitrary names, or network.
    measurement = record[kind]
    digest = measurement["receipt_sha256"]
    filename = directory / (sha(digest) + ".json")
    require(filename.is_file() and not filename.is_symlink(), "missing sanitized receipt")
    receipt = read_locked(filename, digest)
    for key in ("host_alias", "app_sha256", "plan_sha256"):
        require(receipt[key] == record[key], kind + " receipt identity mismatch")
    require(receipt["kind"] == kind, kind + " receipt kind mismatch")
    require(instant(record["measured_from"]) <= instant(receipt["observed_at"]) <=
            instant(record["measured_to"]), kind + " receipt outside measurement window")
    require(receipt["measurement"] == {k: v for k, v in measurement.items() if k != "receipt_sha256"},
            kind + " receipt does not match reported measurements")


def verify(plan, record, receipts):
    require(plan["schema"] == record["schema"] == SCHEMA, "unsupported schema")
    require(plan["host_alias"] == record["host_alias"] and bool(plan["host_alias"]), "host mismatch")
    require(bool(plan["host_alias"]) and re.fullmatch(r"[a-z0-9-]{1,48}", plan["host_alias"]),
            "host alias must be sanitized")
    require(plan["target_kind"] == record["target_kind"] == "intended_host",
            "disposable development or CI is not intended-host evidence")
    require(plan["app_sha256"] == record["app_sha256"], "app digest mismatch")
    sha(plan["app_sha256"])
    require(plan["model_sha256"] == record["model_sha256"] == MODEL_SHA256, "wrong pinned local model")
    require(instant(plan["frozen_at"]) <= instant(record["measured_from"]) < instant(record["measured_to"]),
            "measurement must follow a frozen plan")
    limits = plan["limits"]
    # Require measurements against all precommitted limits; never silently default a threshold.
    constraints = ("max_submission_spread_ms", "max_queue_ms", "max_inference_ms",
                   "max_restore_ms", "max_rollback_ms",
                   "max_data_loss_seconds", "min_backup_retention_seconds")
    for field in constraints:
        whole(limits[field], field, minimum=1 if field != "max_data_loss_seconds" else 0)

    cost, resources = record["cost"], record["resources"]
    require(cost["plan_eligible"] is True and cost["paid_or_trial"] is False
            and cost["budget_stop_verified"] is True and cost["architecture_verified"] is True
            and whole(cost["charged_minor_units"], "actual charge") == 0,
            "zero-cost plan, no-trial and budget stop not proved")
    require(re.fullmatch(r"[A-Z]{3}", cost["currency"]), "record the observed charge currency")
    proof(receipts, "cost", record)
    for family in ("memory", "disk"):
        peak = whole(resources[family + "_peak_bytes"], family + " peak", minimum=1)
        limit = whole(resources[family + "_limit_bytes"], family + " entitlement", minimum=1)
        require(peak < limit, family + " entitlement exceeded or no headroom recorded")
    require(whole(resources["peak_cpu_millicores"], "CPU peak", minimum=1) <=
            whole(resources["cpu_limit_millicores"], "CPU entitlement", minimum=1), "CPU entitlement exceeded")
    require(resources["worker_private"] is True and resources["database_private"] is True,
            "worker and database privacy not proved")
    require(resources["db_backend"] == "postgresql", "SQLite or unverified database is not host proof")
    proof(receipts, "resources", record)

    workload = record["workload"]
    require(workload["verified_real_public_sources"] is True and workload["mode"] == "investigate",
            "synthetic/evidence-only workload is not host inference proof")
    require(workload["authenticated_test_callers_verified"] is True,
            "authenticated test callers not verified")
    proof(receipts, "workload", record)
    jobs = workload["jobs"]
    require(isinstance(jobs, list) and len(jobs) == JOBS, "require exactly 30 queued generation observations")
    aliases, callers, queued, completed = set(), set(), [], []
    measurement_start = instant(record["measured_from"])
    measurement_end = instant(record["measured_to"])
    for job in jobs:
        alias = job["job_alias"]
        require(isinstance(alias, str) and re.fullmatch(r"[a-z0-9-]{1,48}", alias) and alias not in aliases,
                "missing or duplicate sanitized job alias")
        aliases.add(alias)
        caller = job["caller_alias"]
        require(isinstance(caller, str) and re.fullmatch(r"[a-z0-9-]{1,48}", caller) and caller not in callers,
                "missing or duplicate authenticated test caller alias")
        callers.add(caller)
        enqueued, finished = instant(job["queued_at"]), instant(job["completed_at"])
        require(measurement_start <= enqueued < finished <= measurement_end,
                "job queue/completion timestamps outside measurement window or inverted")
        queued.append(enqueued)
        completed.append(finished)
        require(job["state"] == "completed" and job["local_inference_status"] == "generated"
                and job["fallback"] is False and job["source_citations_verified"] is True,
                "a queued job failed actual local generation or citation verification")
        queue_ms = whole(job["queue_ms"], "queue time")
        generation_ms = whole(job["generation_ms"], "generation time", minimum=1)
        require(queue_ms <= limits["max_queue_ms"], "queue limit exceeded")
        require(generation_ms <= limits["max_inference_ms"], "inference limit exceeded")
        elapsed = finished - enqueued
        elapsed_us = (elapsed.days * 86400 + elapsed.seconds) * 1_000_000 + elapsed.microseconds
        require((queue_ms + generation_ms) * 1000 <= elapsed_us,
                "elapsed job time shorter than recorded queue plus generation")

    # Neither 30 sequential reports nor a client-side submission claim proves
    # this workload. Require a shared instant with all 30 admitted and pending.
    require(max(queued) < min(completed), "30 jobs not concurrently outstanding")
    spread = max(queued) - min(queued)
    spread_us = (spread.days * 86400 + spread.seconds) * 1_000_000 + spread.microseconds
    require(spread_us <= limits["max_submission_spread_ms"] * 1000, "submission spread limit exceeded")

    isolation, recovery, rollback = (record[key] for key in ("isolation", "recovery", "rollback"))
    whole(isolation["distinct_test_tenants"], "test tenants", minimum=2)
    require(isolation["authenticated_browser"] is True
            and isolation["outsider_denied_before_and_after_restore"] is True
            and isolation["artifact_downloads_checked"] is True, "tenant and browser checks incomplete")
    proof(receipts, "isolation", record)
    sha(recovery["backup_sha256"])
    require(recovery["separate_restore_target"] is True
            and recovery["backup_digest_verified"] is True
            and recovery["roles_and_artifacts_verified"] is True, "isolated database restore not proved")
    require(whole(recovery["backup_retention_seconds"], "backup retention") >=
            limits["min_backup_retention_seconds"], "backup retention limit missed")
    require(whole(recovery["restore_ms"], "restore duration", minimum=1) <= limits["max_restore_ms"],
            "restore time limit exceeded")
    require(whole(recovery["data_loss_seconds"], "restore data loss") <= limits["max_data_loss_seconds"],
            "data loss limit exceeded")
    proof(receipts, "recovery", record)
    require(sha(rollback["previous_app_sha256"]) != record["app_sha256"]
            and rollback["isolated_restore_copy"] is True
            and rollback["schema_compatible"] is True and rollback["workload_and_isolation_rechecked"] is True,
            "prior image rollback not proved")
    require(whole(rollback["rollback_ms"], "rollback duration", minimum=1) <= limits["max_rollback_ms"],
            "rollback time limit exceeded")
    proof(receipts, "rollback", record)
    return {"record_matches_declared_thresholds": True, "queued_generations": JOBS,
            "human_verification_required": True, "production_host_verified_by_this_tool": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--record-sha256", required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    args = parser.parse_args()
    try:
        plan = read_locked(args.plan, args.plan_sha256)
        record = read_locked(args.record, args.record_sha256)
        require(record["plan_sha256"] == args.plan_sha256, "record does not bind the frozen plan")
        result = verify(plan, record, args.receipts)
    except (ValueError, TypeError, KeyError, OSError) as error:
        print(json.dumps({"record_matches_declared_thresholds": False, "error": str(error)}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
