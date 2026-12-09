"""Exercise real CPU claim screening on a licensed measurement study, not a holdout."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from ares.api import create_app
from ares.claim_review import MODEL_SHA, POLICY, REVISION, load
from ares.documents import parse_pmc_record
from scripts.capture_release_runs import capture_runs
from scripts.export_release_outputs import export_rows

DOI = "10.2196/10418"
PMC = "PMC6329418"
QUESTION = "iPhone mean daily step count compared with pedometer in the free-living validation study"
CLAIMS = {
    "direction": ("The mean step count measured using the iPhone was lower than that measured using the pedometer.",
                  "support"),
    "reversed": ("The mean step count measured using the iPhone was higher than that measured using the pedometer.",
                 "contradiction"),
    "unmeasured_population": ("In children the mean step count measured using the iPhone was lower than that measured using the pedometer.",
                              None),
}

BATCH_CLAIMS = {
    "batch_direction": ("The mean step count measured using the iPhone was lower than that measured using the pedometer.",
                        "support"),
    "batch_reversed": ("The iPhone measured a higher mean daily step count than the pedometer.", "contradiction"),
    "batch_rephrased": ("The mean daily step count was higher with the iPhone than with the pedometer.", "contradiction"),
    "batch_unmeasured_population": (
        "In children the mean step count measured using the iPhone was lower than that measured using the pedometer.",
        None),
}



def probe(case, archive, archive_hash, folder, question=QUESTION, *, batch=False):
    statement, expected = (BATCH_CLAIMS if batch else CLAIMS)[case]
    if batch:
        question = statement
    unmeasured = case.endswith("unmeasured_population")
    case_dir = folder / case
    case_dir.mkdir()
    token = "a" * 40
    claim_input = {case: {"case_id": case, "claim": statement, "question": question,
                          "run_mode": "provided_corpus", "corpus_sha256": archive_hash}}
    app = create_app(case_dir / "probe.sqlite", {"researcher": token}, auto_process=False)
    document = BytesIO()
    pdf = Canvas(document, invariant=True)
    pdf.setFont("Helvetica", 8)
    pdf.drawString(34, 720, statement)
    pdf.save()
    with TestClient(app, headers={"Authorization": "Bearer " + token}) as api:
        def post(path, **kwargs):
            return api.post(path, **kwargs).raise_for_status().json()

        def get(path):
            return api.get(path).raise_for_status().json()

        project_id = post("/projects", json={"name": "CPU screening development probe"})["id"]
        project = f"/projects/{project_id}"
        draft = post(project + "/sources/pdf", content=document.getvalue(), headers={"Content-Type": "application/pdf"},
                     params={"title": "Public development check", "license_status": "CC0 probe wording"})["id"]
        draft_path = project + f"/sources/{draft}"
        offered = get(draft_path + "/draft-excerpts")
        excerpt = next(x for x in offered["candidates"] if x["quote"] == statement)
        selection = {
            **{f: excerpt[f] for f in ("page", "start_offset", "end_offset")}, "source_digest": offered["source_digest"],
            "fingerprint": {"subject": "iPhone", "outcome": "physical activity",
                            "measurement": "step count", "study_design": "cross-sectional",
                            "population_or_material": "children" if unmeasured else "healthy adults",
                            "conditions": "free-living"},
        }
        with app.state.storage.connect() as db:
            app.state.storage.add_source(db, project_id, archive, "researcher")
        if batch:
            response = post(draft_path + "/draft-batch", json={"excerpts": [selection], "external": False})
            assert response["jobs_created"] == 1
            queued, = response["runs"]
            job = {"id": queued["run_id"], "status": queued["status"]}
        else:
            claim = post(draft_path + "/draft-claims", json=selection)["id"]
            job = post(project + "/runs", json={"question": question, "claim_id": claim,
                                               "mode": "evidence_only", "external": False, "crossref": False})
        assert job["status"] == "queued" and app.state.engine.run_once()
        path = project + "/runs/" + job["id"]
        report = get(path + "/report")
        assert report["question"] == question
        if batch:
            [item] = get(draft_path + "/draft-packet")["items"]
            assert (item["run_id"], item["draft_quote"], item["status"]) == (job["id"], statement, "completed")
            assert api.get(draft_path + "/original.pdf").raise_for_status().content == document.getvalue()
        capture = case_dir / "capture"
        capture_runs(api, claim_input, {case: {"project_id": project_id, "run_id": job["id"],
                                              "corpus_sha256": archive_hash}},
                     capture, extractor_revision="ares-jats-custody-development", model_pin=MODEL_SHA)
        ledger = json.loads((capture / "captures.jsonl").read_bytes())
        row, = export_rows(claim_input, {case: ledger}, capture, capture / "archives")
        screen = report["claim_screen"]
        def exact(text):
            normalized = text.lower().replace(",", "")
            return all(token in normalized for token in ("9253", "10530", "step count"))

        marks = [bool(f and f["canonical_study_id"] == DOI and exact(f["quote"])) for f in row["findings"]]
        exact_in_cited_passages = any(c["study_id"] == DOI and exact(c["quote"]) for c in report["citations"])
        return {"case": case, "expected_development_stance": expected, "exported_stance": row["stance"],
                "stance_status": row["stance_status"], "screen_status": screen["status"],
                "pairs_attempted": screen["attempted"],
                "model_signals": [i["signal"] for i in screen["items"] if i["reason"] == "model_prediction"],
                "exact_in_cited_passages": exact_in_cited_passages,
                "first_exact_result": bool(marks and marks[0]) if not unmeasured else None,
                "any_exact_result": any(marks) if not unmeasured else None,
                "adult_result_retrieved_as_context": any(marks) if unmeasured else None,
                "query_scope": report["retrieval"].get("query_scope"),
                "population_review_step": any(step["code"] == "population_review_required"
                                              for step in report["evidence_next_steps"]),
                "specialist_domain": (report.get("domain_specialist") or {}).get("domain"),
                "provenance_candidates_checked": len((report.get("domain_provenance_critic") or {}).get("candidates", [])),
                "researcher_assessment": report["assessment"], "verified_worker_completed_at": ledger["completed_at"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--require-screen", action="store_true", help="Require verified originals to reach actual model screening")
    parser.add_argument("--question", default=QUESTION, help="Run a clearly labeled development query variant")
    parser.add_argument("--batch", action="store_true", help="Use the combined draft-review queue entry point")
    args = parser.parse_args()
    # The archive and model must already be present. No external key or inference API.
    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_CLAIM_REVIEW=POLICY, HF_HUB_OFFLINE="1")
    raw = args.archive.read_bytes()
    archive_hash = sha256(raw).hexdigest()
    archive = parse_pmc_record(raw, PMC)
    assert archive["study_id"] == DOI and archive["document"]["identity_status"] == "matched"
    assert archive["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    _, session = load()
    assert session.get_providers() == ["CPUExecutionProvider"]
    with TemporaryDirectory(prefix="ares-cpu-screen-") as temporary:
        cases = BATCH_CLAIMS if args.batch else CLAIMS
        checks = [probe(case, archive, archive_hash, Path(temporary), args.question, batch=args.batch)
                  for case in cases]
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump({"scope": "public_development_provided_archive_only", "doi": DOI,
                   "entry_point": "draft_batch" if args.batch else "single_claim",
                   "query": None if args.batch else args.question, "archive_sha256": archive_hash, "model_revision": REVISION, "model_sha256": MODEL_SHA,
                   "runtime": "CPUExecutionProvider", "cases": checks}, stream, indent=2)
        stream.write("\n")
    for check in checks:
        print(json.dumps(check))
    if args.require_screen:
        adult = [row for row in checks if not row["case"].endswith("unmeasured_population")]
        protected = [row for row in checks if row["case"].endswith("unmeasured_population")]
        assert all(row["screen_status"] == "completed" and row["pairs_attempted"] > 0
                   and row["exported_stance"] == row["expected_development_stance"]
                   for row in adult), "Pinned model did not produce the expected real-original development results"
        assert all(row["screen_status"] == "population_review_required" and row["pairs_attempted"] == 0
                   and row["exported_stance"] is None and row["model_signals"] == [] and row["population_review_step"]
                   for row in protected), "Adult evidence must not produce an automated stance for children"
        assert all(row["exact_in_cited_passages"] and row["any_exact_result"]
                   for row in checks if not row["case"].endswith("unmeasured_population")), (
            "The adult comparisons must cite both original day-level values, not just the expected stance."
        )
        assert all(row["researcher_assessment"] == "inconclusive" for row in checks)
        if args.batch:
            assert all((row["query_scope"] is None) == row["case"].endswith("unmeasured_population")
                       for row in checks)


if __name__ == "__main__":
    main()
