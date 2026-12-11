"""Replay combined draft traceability with a licensed materials original."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from ares.api import create_app
from ares.documents import parse_pmc_record
from ares.text_spans import sentence_spans
from scripts.draft_suggestion_coverage_case import DOI, KEY, PMC, PREFIXES


def check(raw):
    paper = parse_pmc_record(raw, PMC)
    assert paper["study_id"] == DOI and paper["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    assert paper["document"]["identity_status"] == "matched"
    passage = next(paper["text"][a:b] for a, b in sentence_spans(paper["text"])
                   if paper["text"].startswith(PREFIXES[0], a))
    data = BytesIO()
    pdf = Canvas(data, pagesize=(1200, 740), invariant=True)
    pdf.setFont("Helvetica", 8)
    pdf.drawString(55, 600, passage)
    pdf.save()
    original = data.getvalue()
    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_CLAIM_REVIEW="off")
    with TemporaryDirectory(prefix="ares-draft-domain-") as temp:
        app = create_app(Path(temp) / "project.sqlite", {"reviewer": KEY}, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + KEY}) as api:
            pid = api.post("/projects", json={"name": "Published materials development check"}).raise_for_status().json()["id"]
            root = f"/projects/{pid}"
            created = api.post(root + "/sources/pdf", content=original,
                               headers={"Content-Type": "application/pdf"},
                               params={"license_status": paper["license_status"]}).raise_for_status().json()
            draft = root + "/sources/" + created["id"]
            preview = api.get(draft + "/draft-excerpts").raise_for_status().json()
            excerpt, = preview["candidates"]
            assert excerpt["quote"] == passage
            selection = {key: excerpt[key] for key in ("page", "start_offset", "end_offset")}
            selection.update(source_digest=preview["source_digest"],
                             fingerprint={"subject": "pervious concrete", "outcome": "flexural strength"})
            with app.state.storage.connect() as db:
                app.state.storage.add_source(db, pid, paper, "reviewer")
            [run] = api.post(draft + "/draft-batch", json={
                "excerpts": [selection], "external": False,
            }).raise_for_status().json()["runs"]
            assert app.state.engine.run_once()
            status = api.get(root + "/runs/" + run["run_id"]).raise_for_status().json()
            assert status["status"] == "completed"
            [entry] = api.get(draft + "/draft-packet").raise_for_status().json()["items"]
            report = entry["report"]
            assert report["assessment"] == "inconclusive"
            assert report["domain_specialist"]["domain"] == "technology_materials"
            checks = report["domain_provenance_critic"]["candidates"]
            assert checks and any(c["exact_span"] and "primary_fulltext_not_verified" not in c["review_needed"]
                                  for c in checks)
            assert all("independent_corroboration_not_established" in c["review_needed"] for c in checks)
            exported = api.get(draft + "/draft-packet.pdf").raise_for_status().content
            text = " ".join(subprocess.check_output(["pdftotext", "-", "-"], input=exported).decode().split())
            assert "Domain specialist" in text and "Provenance Critic" in text
            assert api.get(draft + "/original.pdf").raise_for_status().content == original
    return {"study": DOI, "archive_sha256": sha256(raw).hexdigest(), "candidates_checked": len(checks),
            "worker_completed": True, "assessment": "inconclusive", "pdf_and_original_verified": True,
            "scope": "Known licensed source and controlled draft excerpt only; not independent scientific acceptance."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.archive.read_bytes()), indent=2))


if __name__ == "__main__":
    main()
