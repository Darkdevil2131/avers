"""Replay genuine, known-paper JATS archives through the local draft API."""
import argparse
import json
from pathlib import Path
from io import BytesIO
from subprocess import check_output
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from ares.api import create_app
from ares.documents import parse_pmc_record


def main(first, second, programme_only=None):
    actor = {"local-reviewer": "r" * 40}
    records = [(first, "PMC9946830"), (second, "PMC9946835")]
    if programme_only:
        records.append((programme_only, "PMC9946832"))
    articles = [parse_pmc_record(path.read_bytes(), pmcid) for path, pmcid in records]
    stream = BytesIO()
    pdf = canvas.Canvas(stream)
    pdf.drawString(40, 740, "JWST detected carbon dioxide in the atmosphere of the exoplanet WASP-39b.")
    pdf.save()
    original = stream.getvalue()
    with TemporaryDirectory() as directory:
        app = create_app(Path(directory) / "research.db", actor, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + actor["local-reviewer"]}) as api:
            pid = api.post("/projects", json={"name": "WASP-39b provenance case"}).raise_for_status().json()["id"]
            root = f"/projects/{pid}"
            for article in articles:
                with app.state.engine.database.connect() as db:
                    app.state.engine.database.add_source(db, pid, article, "local-reviewer")
            source = api.post(root + "/sources/pdf", params={"license_status": "CC0 walkthrough question"},
                              content=original, headers={"Content-Type": "application/pdf"}).raise_for_status().json()
            path = root + "/sources/" + source["id"]
            excerpts = api.get(path + "/draft-excerpts").raise_for_status().json()
            [excerpt] = excerpts["candidates"]
            pick = {key: excerpt[key] for key in ("page", "start_offset", "end_offset")}
            pick["source_digest"] = excerpts["source_digest"]
            pick["fingerprint"] = {"subject": "WASP-39b"}
            api.post(path + "/draft-batch", json={"excerpts": [pick], "external": False}).raise_for_status()
            assert app.state.engine.run_once()
            packet = api.get(path + "/draft-packet").raise_for_status().json()
            [item] = packet["items"]
            exported = api.get(path + "/draft-packet.pdf").raise_for_status().content
            text = " ".join(check_output(["pdftotext", "-", "-"], input=exported).decode().split())
            [shared] = item["report"]["shared_observation_pointers"]
            assert (shared["programme"], shared["observation"]) == ("1366", "4")
            assert item["report"]["assessment"] == "inconclusive"
            assert "Shared publisher pointer:" in text and "instrument may differ" in text
            decisions = {row["citation"]: row["observation_independence"]
                         for row in item["report"]["space_observation_review"]}
            assert all(decisions[label] == "shared_publisher_pointer" for label in shared["citations"])
            assert "Check the visit, exposure IDs, and instrument in MAST." in text
            if programme_only:
                unverified = [citation["label"] for citation in item["report"]["citations"]
                              if citation["url"].endswith("/PMC9946832/")]
                assert unverified and all(decisions[label] == "unknown" for label in unverified)
                assert "Observation independence is unverified." in text
            candidate = item["revision_candidates"][0]
            follow_up = ("Check the NIRSpec product identifiers and the transit epochs in MAST "
                         "before counting these as separate observations.")
            approved = api.post(path + "/draft-revision.pdf", json={
                "source_digest": excerpts["source_digest"],
                "changes": [{"claim_id": item["claim_id"], "candidate_id": candidate["id"]}],
                "follow_ups": {item["claim_id"]: follow_up},
            }).raise_for_status().content
            revision = " ".join(check_output(["pdftotext", "-", "-"], input=approved).decode().split())
            body, changes = revision.split("Change record", 1)
            assert "Revision 1; assessment: inconclusive" in body
            assert "Shared publisher pointer:" in changes and "instrument may differ" in changes
            assert "PMC9946830" in changes and "PMC9946835" in changes and "Next:" in changes
            assert "Researcher follow-up: " + follow_up in changes
            assert api.get(path + "/original.pdf").raise_for_status().content == original
            print(json.dumps({"assessment": item["report"]["assessment"], "shared_pointer": shared,
                              "observation_independence": decisions,
                              "archive_checksums": [a["document"]["original_sha256"] for a in articles],
                              "selected_claims": len(packet["items"]), "approved_pdf_retained_caveats": True,
                              "approved_pdf_retained_researcher_follow_up": True,
                              "original_unchanged": True}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("first", type=Path, help="NCBI OAI XML of PMC9946830")
    parser.add_argument("second", type=Path, help="NCBI OAI XML of PMC9946835")
    parser.add_argument("--programme-only", type=Path, help="NCBI OAI XML of PMC9946832")
    args = parser.parse_args()
    main(args.first, args.second, args.programme_only)
