"""Replay the subject screen over two verified, preloaded CC BY articles."""
import argparse
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from ares.api import create_app
from ares.documents import parse_pmc_record
from ares.replay import verify_findings

TARGET = "10.3390/polym15051122"
CONTROL = "10.3390/ma17215208"
CLAIM = "Optimized recycled PET masonry veneers had a compressive strength of 1.48 MPa."


def archive(path, pmcid, doi):
    record = parse_pmc_record(path.read_bytes(), pmcid)
    if (record["study_id"] != doi or record["document"]["identity_status"] != "matched"
            or record["license_status"] != "https://creativecommons.org/licenses/by/4.0/"):
        raise ValueError(f"Archive identity or reuse status did not match for {pmcid}")
    return record


def replay(literature, claim=CLAIM):
    buffer = BytesIO()
    pdf = Canvas(buffer, invariant=True)
    pdf.drawString(30, 730, claim)
    pdf.save()
    original = buffer.getvalue()
    key = "f" * 40
    with TemporaryDirectory() as folder:
        app = create_app(Path(folder) / "ares.sqlite", {"reviewer": key}, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + key}) as api:
            project = api.post("/projects", json={"name": "Veneer review"}).raise_for_status().json()["id"]
            with app.state.storage.connect() as db:
                for record in literature:
                    app.state.storage.add_source(db, project, record, "reviewer")

            root = "/projects/" + project
            source = api.post(
                root + "/sources/pdf",
                params={"title": "Veneer review note", "license_status": "CC0 test note"},
                content=original, headers={"Content-Type": "application/pdf"},
            ).raise_for_status().json()["id"]
            route = root + "/sources/" + source
            draft = api.get(route + "/draft-excerpts").raise_for_status().json()
            excerpt = next(item for item in draft["candidates"] if item["quote"] == claim)
            jobs = api.post(route + "/draft-batch", json={"external": False, "excerpts": [{
                **{key: excerpt[key] for key in ("page", "start_offset", "end_offset")},
                "source_digest": draft["source_digest"], "statement": claim,
                "fingerprint": {
                    "subject": "PET masonry veneer", "outcome": "compressive strength", "units": "MPa",
                },
            }]}).raise_for_status().json()["runs"]
            assert app.state.engine.run_once()
            run = root + "/runs/" + jobs[0]["run_id"]
            report = api.get(run + "/report").raise_for_status().json()
            saved = api.get(run + "/replay.json").raise_for_status().json()
            assert verify_findings(saved)["match"]
            assert api.get(route + "/original.pdf").raise_for_status().content == original
            return {
                "assessment": report["assessment"],
                "sources": sorted({entry["study_id"] for entry in report["citations"]}),
                "paired_passage_cited": any(
                    "1.48 MPa" in entry["quote"] and "3.96 MPa" in entry["quote"]
                    for entry in report["citations"]
                ),
                "excluded_subject": report["retrieval"]["draft_exclusions"]["subject_unconfirmed"],
                "outcome_check": next((step for step in report["evidence_next_steps"]
                                       if step["code"] == "verify_reported_outcome"), None),
                "original_intact": True, "findings_replay": True,
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--veneer", type=Path, required=True)
    parser.add_argument("--concrete", type=Path, required=True)
    parser.add_argument("--expect", choices=("baseline", "patched", "outcome-check"), required=True)
    args = parser.parse_args()
    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_ORCHESTRATION="langgraph")
    literature = (archive(args.veneer, "PMC10006951", TARGET),
                  archive(args.concrete, "PMC11547433", CONTROL))
    result = replay(literature)
    print(json.dumps(result, indent=2))
    assert result["assessment"] == "inconclusive"
    assert result["sources"] == ([] if args.expect == "baseline" else [TARGET])
    if args.expect == "outcome-check":
        assert result["paired_passage_cited"] and result["outcome_check"]["citations"]
        for claim in (
            "Optimized recycled PET masonry veneers had a flexural strength of 1.48 MPa.",
            "Optimized recycled PET masonry veneers had a compressive strength of 3.96 MPa after 90 days.",
        ):
            control = replay(literature, claim)
            assert control["assessment"] == "inconclusive" and control["outcome_check"] is None
            print(json.dumps({"control": claim, **control}, indent=2))



if __name__ == "__main__":
    main()
