"""Replay the WASP target gate on a genuine, already-collected Crossref record."""
import argparse
import hashlib
from html import unescape
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from ares.api import create_app


def plain(value):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", value)).split())


def main(snapshot):
    raw = snapshot.read_bytes()
    work = json.loads(raw)["message"]
    assert work["DOI"].casefold() == "10.1093/mnras/stae1230"
    title, abstract = plain(work["title"][0]), plain(work["abstract"])
    license_url = "https://creativecommons.org/licenses/by/4.0/"
    assert any(entry["URL"] == license_url for entry in work["license"])
    article = {"title": title, "url": "https://doi.org/10.1093/mnras/stae1230",
               "study_id": work["DOI"], "text": abstract, "license_status": license_url,
               "origin": "crossref_abstract"}
    assert "WASP-39 b" in title and "WASP-39 b" in abstract
    draft = BytesIO()
    first_page = canvas.Canvas(draft)
    first_page.drawString(40, 740, "The work compared two NIRSpec modes for WASP-39b across different observing epochs.")
    first_page.save()
    credentials = {"reviewer": "r" * 40}
    with TemporaryDirectory() as folder:
        app = create_app(Path(folder) / "research.db", credentials, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + credentials["reviewer"]}) as api:
            project = api.post("/projects", json={"name": "WASP catalogue spelling replay"}).raise_for_status().json()["id"]
            with app.state.engine.database.connect() as db:
                app.state.engine.database.add_source(db, project, article, "reviewer")
            root = f"/projects/{project}"
            source = api.post(root + "/sources/pdf", params={"license_status": "CC0 replay question"},
                              headers={"Content-Type": "application/pdf"}, content=draft.getvalue()).raise_for_status().json()
            path = root + "/sources/" + source["id"]
            preview = api.get(path + "/draft-excerpts").raise_for_status().json()
            [excerpt] = preview["candidates"]
            pick = {k: excerpt[k] for k in ("page", "start_offset", "end_offset")}
            pick.update(source_digest=preview["source_digest"],
                        fingerprint={"subject": "WASP-39b", "measurement": "NIRSpec"})
            item = api.post(path + "/draft-batch", json={"excerpts": [pick], "external": False}).raise_for_status().json()["runs"][0]
            assert app.state.engine.run_once()
            report = api.get(root + "/runs/" + item["run_id"] + "/report").raise_for_status().json()
            matches = [c for c in report["citations"] if c["url"] == article["url"]]
            print(json.dumps({"matching_citations": len(matches), "assessment": report["assessment"],
                              "draft_exclusions": report["retrieval"]["draft_exclusions"],
                              "snapshot_sha256": hashlib.sha256(raw).hexdigest()}, indent=2))
            assert matches and all(c["draft_context"]["subject"] == "present" for c in matches)
            assert report["assessment"] == "inconclusive"
            for citation in matches:
                assert abstract[citation["start_offset"]:citation["end_offset"]] == citation["quote"]
            assert api.get(path + "/original.pdf").raise_for_status().content == draft.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path, help="Crossref works JSON for 10.1093/mnras/stae1230")
    main(parser.parse_args().snapshot)
