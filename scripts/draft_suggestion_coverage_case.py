"""Exercise both coverage modes on two exact excerpts from a licensed study."""
import argparse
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

PMC = "PMC10419802"
DOI = "10.3390/ma16155222"
PREFIXES = (
    "The flexural strength test showed an increase",
    "Whereas the replacement of 10% rubber waste aggregate",
)
KEY = "a" * 40


def check(raw):
    paper = parse_pmc_record(raw, PMC)
    assert paper["study_id"] == DOI and paper["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    sentences = [paper["text"][a:b] for a, b in sentence_spans(paper["text"])]
    passages = [next(text for text in sentences if text.startswith(prefix)) for prefix in PREFIXES]
    stream = BytesIO()
    # Put verbatim excerpts on controlled pages; no measurements are simulated.
    canvas = Canvas(stream, pagesize=(1200, 740), invariant=True)
    for line in passages:
        canvas.setFont("Helvetica", 8)
        canvas.drawString(55, 600, line)
        canvas.showPage()
    canvas.save()
    original = stream.getvalue()
    os.environ["ARES_LEXICAL_ONLY"] = "1"

    with TemporaryDirectory() as temp:
        app = create_app(Path(temp) / "ares.sqlite", {"reviewer": KEY}, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + KEY}) as api:
            project = api.post("/projects", json={"name": "Published passage coverage"}).raise_for_status().json()
            root = f"/projects/{project['id']}/sources"
            source = api.post(root + "/pdf", params={"license_status": paper["license_status"]},
                              content=original, headers={"Content-Type": "application/pdf"}).raise_for_status().json()
            path = root + "/" + source["id"]
            preview = api.get(path + "/draft-excerpts", params={"quantitative": True}).raise_for_status().json()
            assert [item["quote"] for item in preview["candidates"]] == passages
            first, second = preview["candidates"]

            def packet():
                return api.get(path + "/draft-packet").raise_for_status().json()

            def selected(item):
                return {**{key: item[key] for key in ("page", "start_offset", "end_offset")},
                        "source_digest": preview["source_digest"]}

            initial = packet()["coverage"]["suggestions"]
            assert [r["standard"]["suggested"] for r in initial] == [1, 0]
            assert [r["quantitative"]["suggested"] for r in initial] == [1, 1]
            assert [r["quantitative"]["not_in_packet"] for r in initial] == [1, 1]
            api.post(path + "/draft-batch", json={
                "excerpts": [selected(first), selected(second)], "external": False,
            }).raise_for_status()
            assert [r["quantitative"]["selected"] for r in packet()["coverage"]["suggestions"]] == [1, 1]
            assert api.app.state.engine.run_once() and api.app.state.engine.run_once()
            reviewed = packet()
            assert [r["quantitative"]["completed"] for r in reviewed["coverage"]["suggestions"]] == [1, 1]
            assert all(item["report"]["assessment"] == "inconclusive" for item in reviewed["items"])
            assert api.get(path + "/original.pdf").raise_for_status().content == original
            pdf = api.get(path + "/draft-packet.pdf").raise_for_status().content
            extracted = " ".join(subprocess.check_output(["pdftotext", "-", "-"], input=pdf).decode().split())
            assert "Page 2 (quantitative): 1 flagged; 1 selected; 1 completed" in extracted
    return {
        "study": DOI, "verbatim_passages": len(passages), "standard_suggestions": 1,
        "quantitative_suggestions": 2, "completed_reviews": 2, "all_inconclusive": True,
        "original_preserved": True, "pdf_coverage_verified": True,
        "scope": "Known publication, no autonomous discovery or scientific acceptance claim.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.archive.read_bytes()), indent=2))


if __name__ == "__main__":
    main()
