"""Software gate fixtures only, never real host acceptance evidence."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.check_intended_host import MODEL_SHA256, SCHEMA, verify

NOW = "2026-12-05T04:00:00+00:00"
BEFORE = "2026-12-05T03:00:00+00:00"


def save(directory, data):
    raw = json.dumps(data, sort_keys=True).encode()
    checksum = hashlib.sha256(raw).hexdigest()
    path = directory / f"{checksum}.json"
    path.write_bytes(raw)
    return path, checksum


def setup(tmp_path):
    plan = {"schema": SCHEMA, "host_alias": "software-fixture",
            "target_kind": "intended_host", "app_sha256": "a" * 64, "model_sha256": MODEL_SHA256,
            "frozen_at": BEFORE, "limits": {"max_submission_spread_ms": 1000,
            "max_queue_ms": 30_000, "max_inference_ms": 30_000,
            "max_restore_ms": 75_000, "max_rollback_ms": 75_000, "max_data_loss_seconds": 60,
            "min_backup_retention_seconds": 86_400}}
    plan_file, plan_hash = save(tmp_path, plan)
    record = dict(plan, plan_sha256=plan_hash, measured_from=BEFORE, measured_to=NOW)
    record.update(
        cost={"plan_eligible": True, "paid_or_trial": False, "budget_stop_verified": True,
              "architecture_verified": True, "charged_minor_units": 0, "currency": "INR"},
        resources={"memory_peak_bytes": 50, "memory_limit_bytes": 100, "disk_peak_bytes": 50,
                   "disk_limit_bytes": 100, "peak_cpu_millicores": 50, "cpu_limit_millicores": 100,
                   "worker_private": True, "database_private": True,
                   "db_backend": "postgresql"},
        workload={"verified_real_public_sources": True, "authenticated_test_callers_verified": True,
                  "mode": "investigate",
                  "jobs": [{"job_alias": f"job-{i}", "caller_alias": f"caller-{i}",
                            "state": "completed", "local_inference_status": "generated",
                            "fallback": False, "source_citations_verified": True, "queue_ms": 17,
                            "generation_ms": 2500,
                            "queued_at": f"2026-12-05T03:00:07.{i:03d}+00:00",
                            "completed_at": f"2026-12-05T03:{i + 1:02d}:00+00:00"}
                           for i in range(30)]},
        isolation={"distinct_test_tenants": 2, "authenticated_browser": True,
                   "outsider_denied_before_and_after_restore": True, "artifact_downloads_checked": True},
        recovery={"backup_sha256": "b" * 64, "separate_restore_target": True, "backup_digest_verified": True,
                  "roles_and_artifacts_verified": True, "backup_retention_seconds": 86_400,
                  "restore_ms": 12_500, "data_loss_seconds": 55},
        rollback={"previous_app_sha256": "c" * 64, "isolated_restore_copy": True,
                  "schema_compatible": True, "workload_and_isolation_rechecked": True, "rollback_ms": 5000},
    )
    for kind in ("cost", "resources", "workload", "isolation", "recovery", "rollback"):
        receipt = {"kind": kind, "measurement": dict(record[kind]), "observed_at": NOW}
        receipt.update({key: record[key] for key in ("host_alias", "app_sha256", "plan_sha256")})
        _, record[kind]["receipt_sha256"] = save(tmp_path, receipt)
    return plan, plan_file, plan_hash, record


def test_cli_verifies_locked_receipts_without_claiming_deployment(tmp_path):
    _, plan_path, plan_hash, record = setup(tmp_path)
    record_path, record_hash = save(tmp_path, record)
    invocation = [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/check_intended_host.py"),
                  "--plan", str(plan_path), "--plan-sha256", plan_hash, "--record", str(record_path),
                  "--record-sha256", record_hash, "--receipts", str(tmp_path)]
    result = subprocess.run(invocation, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {"record_matches_declared_thresholds": True, "queued_generations": 30,
                                        "human_verification_required": True,
                                        "production_host_verified_by_this_tool": False}
    record_path.write_text("{}")
    result = subprocess.run(invocation, capture_output=True, text=True)
    assert result.returncode == 2 and "record SHA-256 mismatch" in result.stdout


@pytest.mark.parametrize("section,key,value,error", [
    ("cost", "paid_or_trial", True, "zero-cost plan"),
    ("resources", "db_backend", "sqlite", "SQLite"),
    ("workload", "mode", "evidence_only", "evidence-only"),
    ("workload", "authenticated_test_callers_verified", False, "authenticated test callers not verified"),
    ("resources", "disk_peak_bytes", 100, "headroom"),
    ("recovery", "restore_ms", 40_000, "receipt does not match"),
    ("rollback", "schema_compatible", False, "rollback not proved"),
])
def test_missing_or_inconsistent_measurements_fail(section, key, value, error, tmp_path):
    plan, _, _, record = setup(tmp_path)
    record[section][key] = value
    with pytest.raises(ValueError, match=error):
        verify(plan, record, tmp_path)


def test_duplicate_receipt_and_development_evidence_fail(tmp_path):
    plan, _, _, record = setup(tmp_path)
    record["isolation"]["receipt_sha256"] = record["recovery"]["receipt_sha256"]
    with pytest.raises(ValueError, match="receipt kind mismatch"):
        verify(plan, record, tmp_path)
    record["target_kind"] = "development"
    with pytest.raises(ValueError, match="not intended-host evidence"):
        verify(plan, record, tmp_path)


@pytest.mark.parametrize("changes,error", [
    ({"queued_at": "2026-12-05T03:01:01+00:00"}, "30 jobs not concurrently outstanding"),
    ({"queued_at": "2026-12-05T03:00:09+00:00"}, "submission spread limit exceeded"),
    ({"queued_at": "2026-12-05T02:59:59+00:00"}, "outside measurement window"),
    ({"completed_at": "2026-12-05T03:00:05+00:00"}, "timestamps outside"),
    ({"completed_at": "2026-12-05T03:00:09.545+00:00"}, "elapsed job time shorter"),
    ({"caller_alias": "caller-0"}, "duplicate authenticated test caller alias"),
    ({"caller_alias": ""}, "missing or duplicate authenticated test caller alias"),
])
def test_hash_valid_records_need_an_actual_concurrent_burst(changes, error, tmp_path):
    plan, _, _, record = setup(tmp_path)
    workload = record["workload"]
    workload["jobs"][-1].update(changes)
    receipt = {"kind": "workload", "observed_at": NOW,
               "measurement": {k: v for k, v in workload.items() if k != "receipt_sha256"}}
    receipt.update({k: record[k] for k in ("host_alias", "app_sha256", "plan_sha256")})
    _, workload["receipt_sha256"] = save(tmp_path, receipt)
    with pytest.raises(ValueError, match=error):
        verify(plan, record, tmp_path)


def test_legacy_count_only_schema_cannot_prove_concurrency(tmp_path):
    plan, _, _, record = setup(tmp_path)
    plan["schema"] = record["schema"] = "ares-intended-host-v1"
    with pytest.raises(ValueError, match="unsupported schema"):
        verify(plan, record, tmp_path)


def test_job_elapsed_equal_to_queue_plus_generation_is_valid(tmp_path):
    plan, _, _, record = setup(tmp_path)
    workload = record["workload"]
    # The last job enqueues at 03:00:07.029 and records 2,517 ms of work.
    # The exact boundary is valid, without requiring processing overhead.
    workload["jobs"][-1]["completed_at"] = "2026-12-05T03:00:09.546+00:00"
    receipt = {"kind": "workload", "observed_at": NOW,
               "measurement": {k: v for k, v in workload.items() if k != "receipt_sha256"}}
    receipt.update({k: record[k] for k in ("host_alias", "app_sha256", "plan_sha256")})
    _, workload["receipt_sha256"] = save(tmp_path, receipt)
    assert verify(plan, record, tmp_path)["queued_generations"] == 30
