"""Run one real queued generation and verify its provenance in a disposable workspace."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares.api import create_app
from ares.documents import parse_pmc_record
from ares.replay import verify_findings

MODEL_HASH = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
PMC = "PMC10419802"
DOI = "10.3390/ma16155222"
QUESTION = "What measured compressive strength trend did the pervious concrete study report at 28 and 56 curing days, and how could it be checked independently?"


def verified_generation(reasoner):
    """A queued report is not proof of successful local generation."""
    attempts = [attempt for attempt in (reasoner.get("initial_attempt"), reasoner) if attempt]
    completed = (
        reasoner.get("status") == "completed"
        and type(reasoner.get("paid_api_calls")) is int and reasoner["paid_api_calls"] == 0
        and all(a.get("model_sha256") == MODEL_HASH
                and type(a.get("generation_seconds")) in (int, float)
                and 0 < a["generation_seconds"] < 1000
                and type(a.get("peak_process_rss_kib")) is int and a["peak_process_rss_kib"] > 0
                for a in attempts)
    )
    return completed, [
        {key: a[key] for key in ("status", "model_sha256", "generation_seconds", "peak_process_rss_kib", "cpu_threads") if key in a}
        for a in attempts
    ]


def rehearse(model, archive):
    with model.open("rb") as reader:
        if hashlib.file_digest(reader, "sha256").hexdigest() != MODEL_HASH:
            raise ValueError("Local Qwen model did not match the pinned SHA-256.")
    raw = archive.read_bytes()
    source = parse_pmc_record(raw, PMC)
    if (source["study_id"] != DOI or source["document"]["identity_status"] != "matched"
            or source["license_status"] != "https://creativecommons.org/licenses/by/4.0/"):
        raise ValueError("The source does not match the verified licensed study.")
    os.environ.update(ARES_REASONER_MODEL=str(model.resolve()), ARES_LEXICAL_ONLY="1",
                      ARES_PROPOSAL_GROUNDING="sentence-id-v1", ARES_CLAIM_REVIEW="off", ARES_QUEUE_MODE="db",
                      HF_HUB_OFFLINE="1", OTEL_SDK_DISABLED="true")
    token, other = "a" * 40, "b" * 40
    with TemporaryDirectory(prefix="ares-generated-rehearsal-") as folder:
        app = create_app(Path(folder) / "test.sqlite", {"reviewer": token, "other": other}, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + token}) as api:
            def get(path):
                return api.get(path).raise_for_status().json()

            p = api.post("/projects", json={"name": "Disposable local generation rehearsal"}).raise_for_status().json()["id"]
            root = f"/projects/{p}"
            with app.state.storage.connect() as db:
                s = app.state.storage.add_source(db, p, source, "reviewer")["id"]
            job = api.post(root + "/runs", json={"question": QUESTION, "external": False,
                                                "crossref": False, "mode": "investigate"}).raise_for_status().json()
            if job["status"] != "queued" or not app.state.engine.run_once():
                raise RuntimeError("The authenticated job did not run through the queue.")
            run = root + "/runs/" + job["id"]
            state = get(run)
            if state["status"] != "completed":
                raise RuntimeError(f'Worker job did not produce a completed report: {state["status"]}')
            report = get(run + "/report")
            replay = verify_findings(get(run + "/replay.json"))["match"]
            original = api.get(run + f"/sources/{s}/original").raise_for_status().content
            outsider = api.get(run + "/report", headers={"Authorization": "Bearer " + other}).status_code == 404
            if not replay or original != raw or not outsider or not report["citations"]:
                raise ValueError("Replay, exact source, citations or tenant isolation did not verify.")
            generated, attempts = verified_generation(report["reasoner"])
            return {"scope": "disposable_cloud_sqlite_public_development", "host_acceptance": False,
                    "study_id": DOI, "archive_sha256": hashlib.sha256(raw).hexdigest(),
                    "queued_worker_result": state["status"], "mode": "investigate",
                    "model_verified": generated, "model_attempts": attempts,
                    "reasoner_status": report["reasoner"]["status"], "reasoner_reason": report["reasoner"].get("reason"),
                    "citation_count": len(report["citations"]), "source_replay_verified": replay,
                    "original_archive_preserved": True, "outsider_denied": outsider,
                    "retained_model_candidates": sum(p["kind"] == "model_generated_candidate" for p in report["hypotheses"]),
                    "scientific_assessment": report["assessment"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file.")
    result = rehearse(args.model, args.archive)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return 0 if result["model_verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
