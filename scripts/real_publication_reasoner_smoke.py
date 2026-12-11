"""Paired authenticated LangGraph development probe on three public archives."""
from datetime import datetime
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares.api import create_app
from ares.documents import parse_pmc_record
from ares.replay import verify_findings
from scripts import space_archive_pointer_case as space, pervious_curing_case as concrete
from scripts import local_screening_development_case as steps

MODEL_SHA = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
CASES = {
    "space": (space.PMC, space.DOI, space.CLAIM, space.QUESTION, space.FINGERPRINT),
    "technology": (concrete.PMC, concrete.DOI,
        f"{concrete.MIX} had a compressive strength of 31.9 MPa at 28 days.", concrete.QUESTION,
        {"subject": "pervious concrete", "outcome": "compressive strength", "conditions": concrete.MIX,
         "units": "MPa", "timeframe": "28 days"}),
    "observational_health": (steps.PMC, steps.DOI, steps.CLAIMS["reversed"][0], steps.QUESTION,
        {"subject": "iPhone", "outcome": "physical activity", "measurement": "step count",
         "study_design": "cross-sectional", "population_or_material": "healthy adults", "conditions": "free-living"}),
}


def digest(path):
    with path.open("rb") as f:
        import hashlib
        return hashlib.file_digest(f, "sha256").hexdigest()


def elapsed(a, b):
    return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() * 1000, 3)


def exact_targets(domain, citations, report):
    if domain == "space":
        return (any(all(v in c["quote"] for v in ("10.65", "15.50")) for c in citations)
                and any(p.get("programme") == "2243" for c in citations for p in c.get("data_locations", [])))
    if domain == "technology":
        return (any(step.get("code") == "verify_curing_age" for step in report.get("evidence_next_steps", []))
                and any(all(c.get("curing_table", {}).get("values", {}).get(age) == cell
                            for age, cell in {"28": {"value": "30.0", "column": 3},
                                              "90": {"value": "31.9", "column": 4}}.items())
                        for c in citations))
    return any(all(v in c["quote"].replace(",", "") for v in ("9253", "10530")) for c in citations)


def execute(folder, archive_dir, modes=("evidence_only", "investigate")):
    tokens = {domain: sha256(domain.encode()).hexdigest() for domain in CASES}
    app = create_app(folder / "test.sqlite", tokens, auto_process=False)
    record = []
    comparisons = {}
    for mode in modes:
        queued = []
        for domain, (pmc, doi, statement, question, fingerprint) in CASES.items():
            raw = (archive_dir / (pmc + ".xml")).read_bytes()
            archive = parse_pmc_record(raw, pmc)
            assert archive["study_id"] == doi and archive["document"]["identity_status"] == "matched"
            assert archive["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
            archive_sha = sha256(raw).hexdigest()
            with TestClient(app, headers={"Authorization": "Bearer " + tokens[domain]}) as api:
                project = "/projects/" + api.post("/projects", json={"name": domain}).raise_for_status().json()["id"]
                pdf = concrete.authored_note(statement)
                upload = api.post(project + "/sources/pdf", content=pdf, headers={"Content-Type": "application/pdf"},
                                  params={"license_status": "CC0 development note"}).raise_for_status().json()
                draft = project + "/sources/" + upload["id"]
                offer = api.get(draft + "/draft-excerpts").raise_for_status().json()
                excerpt = next(x for x in offer["candidates"] if x["quote"] == statement)
                claim = api.post(draft + "/draft-claims", json={
                    **{k: excerpt[k] for k in ("page", "start_offset", "end_offset")},
                    "source_digest": offer["source_digest"], "fingerprint": fingerprint,
                }).raise_for_status().json()
                with app.state.storage.connect() as db:
                    app.state.storage.add_source(db, project.rsplit("/", 1)[1], archive, domain)
                job = api.post(project + "/runs", json={"question": question, "claim_id": claim["id"],
                              "mode": mode, "external": False, "crossref": False}).raise_for_status().json()
                assert job["status"] == "queued"
                queued.append((domain, doi, project + "/runs/" + job["id"], draft, pdf, archive_sha))
        for _ in queued:
            assert app.state.engine.run_once()
        for domain, doi, run, draft, pdf, archive_sha in queued:
            with TestClient(app, headers={"Authorization": "Bearer " + tokens[domain]}) as api:
                def get(path):
                    return api.get(path).raise_for_status().json()
                report = get(run + "/report")
                state = get(run)["status"]
                events = get(run + "/events")
                tm = {event["stage"]: event["created_at"] for event in events}
                srcs = {c["source_id"] for c in report["citations"]}
                assert srcs and all(c["study_id"] == doi for c in report["citations"])
                assert api.get(draft + "/original.pdf").raise_for_status().content == pdf
                assert verify_findings(get(run + "/replay.json"))["match"]
                for src in srcs:
                    assert sha256(api.get(run + f"/sources/{src}/original").raise_for_status().content
                                  ).hexdigest() == archive_sha
                citations = report["citations"]
                exact = exact_targets(domain, citations, report)
                comparison = [(c["study_id"], c["start_offset"], c["end_offset"], sha256(c["quote"].encode()).hexdigest())
                              for c in citations]
                assert report["collection"]["requested"] is False and report["assessment"] == "inconclusive"
                model = report["reasoner"]
                screening = report.get("claim_screen") or {}
                attempts = [a for a in (model.get("initial_attempt"), model) if a and mode == "investigate"]
                telemetry = [{k: a.get(k) for k in ("status", "model_sha256", "generation_seconds",
                                                   "peak_process_rss_kib")} for a in attempts]
                row = {
                    "mode": mode, "domain": domain, "source_doi": doi, "archive_sha256": archive_sha,
                    "state": state, "exact_expected_evidence": exact, "verified_citations": len(citations),
                    "assessment": report["assessment"], "report_ms": elapsed(tm["queued"], tm["report"]),
                    "queue_wait_ms": elapsed(tm["queued"], tm["plan"]),
                    "evidence_ready_ms": elapsed(tm["plan"], tm["evidence_ready"]),
                    "worker_ms": elapsed(tm["plan"], tm["report"]),
                    "screen_status": screening.get("status", "disabled"),
                    "screen_pairs_attempted": screening.get("attempted", 0),
                    "screen_model_sha256": screening.get("model_sha256"),
                    "model_status": model["status"], "model_reason": model.get("reason"),
                    "model_sha256": model.get("model_sha256"), "model_seconds": model.get("generation_seconds"),
                    "model_peak_rss_kib": model.get("peak_process_rss_kib"), "model_attempts": telemetry,
                    "model_invoked_and_timed": bool("reasoner_started" in tm and any(
                        a["model_sha256"] == MODEL_SHA and a["generation_seconds"] is not None for a in telemetry
                    )),
                    "fallback_candidates": sum(h["kind"] != "model_generated_candidate" for h in report["hypotheses"]),
                    "retained_model_candidates": sum(h["kind"] == "model_generated_candidate" for h in report["hypotheses"]),
                    "rejected_model_candidates": len(report["critique"].get("rejected_proposals", [])),
                }
                if mode == "evidence_only":
                    assert model["status"] == "not_requested" and "reasoner_started" not in tm
                    comparisons[domain] = comparison
                else:
                    row["same_citations_as_evidence_only"] = comparisons[domain] == comparison
                    assert row["model_sha256"] in {MODEL_SHA, None}
                record.append(row)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    model, inputs, output = args.model, args.inputs, args.output
    if output.exists():
        parser.error("Choose a new output path")
    if digest(model) != MODEL_SHA:
        parser.error("Unexpected Qwen model digest")
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    os.environ.setdefault("ARES_CLAIM_MODEL_CACHE", str(inputs.resolve().parent / "claim-model"))
    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_REASONER_MODEL=str(model.resolve()),
                      ARES_REASONER_CPU_THREADS="4", ARES_BUILD_REVISION=rev,
                      ARES_PROPOSAL_GROUNDING="sentence-id-v1", HF_HUB_OFFLINE="1",
                      ARES_CLAIM_REVIEW=os.environ.get("ARES_CLAIM_REVIEW", steps.POLICY))
    with TemporaryDirectory(prefix="ares-real-source-smoke-") as tmp:
        result = execute(Path(tmp), inputs)
    with output.open("x", encoding="utf-8") as receipt:
        json.dump({"revision": rev, "scope": "provided originals, disposable SQLite and one CPU worker; development only",
                   "matching_model_sha256": MODEL_SHA, "cases": result}, receipt, indent=2)
        receipt.write("\n")
    print(output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
