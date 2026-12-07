"""Trace a published JWST observing programme through a disposable draft report."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares.api import create_app
from ares.documents import parse_pmc_record
from ares.replay import verify_findings
from ares.space_imaging import POLICY
from scripts.pervious_curing_case import authored_note

DOI = "10.1038/s41586-024-07837-8"
PMC = "PMC11424479"
CLAIM = "JWST MIRI observed Eps Ind A with coronagraphic narrowband filters at 10.65 and 15.50 micrometres."
QUESTION = "How was Eps Ind A observed with the JWST MIRI coronagraph and where are the observation data?"
FINGERPRINT = {"subject": "Eps Ind A", "measurement": "MIRI", "study_design": "coronagraphic imaging"}


def observe(archive):
    original = authored_note(CLAIM)
    token, outsider = "a" * 40, "b" * 40
    with TemporaryDirectory() as tmp:
        app = create_app(Path(tmp) / "research.sqlite", {"reviewer": token, "outsider": outsider},
                         auto_process=False)
        with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
            def get(path):
                return client.get(path).raise_for_status()

            def post(path, **body):
                return client.post(path, **body).raise_for_status().json()

            pid = post("/projects", json={"name": "JWST archive pointer development case"})["id"]
            project = f"/projects/{pid}"
            assert get(project + "/sources").json() == []
            uploaded = post(project + "/sources/pdf", content=original,
                            headers={"Content-Type": "application/pdf"},
                            params={"title": "Observing note", "license_status": "CC0 development note"})
            draft = project + "/sources/" + uploaded["id"]
            preview = get(draft + "/draft-excerpts").json()
            excerpt, = preview["candidates"]
            if archive:
                with app.state.storage.connect() as db:
                    app.state.storage.add_source(db, pid, archive, "reviewer")
            claim = post(draft + "/draft-claims", json={
                **{key: excerpt[key] for key in ("page", "start_offset", "end_offset")},
                "source_digest": preview["source_digest"], "fingerprint": FINGERPRINT,
            })
            job = post(project + "/runs", json={"claim_id": claim["id"], "mode": "evidence_only",
                                               "question": QUESTION, "external": archive is None,
                                               "crossref": archive is None})
            assert job["status"] == "queued" and app.state.engine.run_once()
            run = project + "/runs/" + job["id"]
            report = get(run + "/report").json()
            for query in report["collection"]["queries"]:
                assert all(x not in query["query"].casefold() for x in (DOI, PMC.lower(), "2243", "10.65", "15.50"))
            if archive is None:
                assert all('"Eps Ind A"' in query["query"] for query in report["collection"]["queries"])
                assert report["collection"]["queries"][0]["query"] == '"Eps Ind A" AND (MIRI OR JWST)'
            assert report["assessment"] == "inconclusive"
            assert verify_findings(get(run + "/replay.json").json())["match"]
            assert get(draft + "/original.pdf").content == original
            assert client.get(draft + "/original.pdf", headers={"Authorization": "Bearer " + outsider}).status_code == 404
            print(json.dumps({"discovery_queries": report["collection"]["queries"],
                              "collection_errors": report["collection"]["errors"],
                              "retrieved_studies": [c["study_id"] for c in report["citations"]]}), flush=True)
            citations = [c for c in report["citations"] if c["study_id"] == DOI]
            exact = [c for c in citations if c.get("imaging_methods_policy") == POLICY
                     and re.search(r"10\.65 and 15\.50\s*[μµ]m", c["quote"])]
            assert len(exact) == 1, [c["quote"][:400] for c in citations]
            citation, = exact
            assert citation.get("data_locations"), "Exact methods citation must retain original archive provenance."
            pointer = next(p for p in citation["data_locations"] if p["archive"] == "MAST")
            raw = get(run + f'/sources/{citation["source_id"]}/original').content
            assert hashlib.sha256(raw).hexdigest() == pointer["archived_article_sha256"]
            assert pointer["url"] == "https://mast.stsci.edu" and pointer["reuse_status"] == "unverified"
            assert pointer["observation"] is None and not report.get("shared_observation_pointers")
            packet = get(draft + "/draft-packet.pdf").content
            pdf_text = subprocess.run(["pdftotext", "-layout", "-", "-"], input=packet, check=True,
                                      capture_output=True).stdout.decode()
            print(json.dumps({"mode": "provided_archive" if archive else "fresh_discovery",
                              "study": DOI, "programme": pointer["programme"], "observation": None,
                              "original_sha256": pointer["archived_article_sha256"],
                              "assessment": report["assessment"], "packet_contains_programme":
                                  "JWST programme 2243" in pdf_text}), flush=True)
            assert pointer["programme"] == "2243"
            assert "JWST programme 2243" in pdf_text
            assert "Dataset not downloaded; reuse not verified." in pdf_text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use a verified official JATS copy instead of live discovery.")
    args = parser.parse_args()
    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_CLAIM_REVIEW="off")
    archive = parse_pmc_record(args.archive.read_bytes(), PMC) if args.archive else None
    if archive:
        assert archive["study_id"] == DOI and archive["document"]["identity_status"] == "matched"
        assert archive["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    observe(archive)


if __name__ == "__main__":
    main()
