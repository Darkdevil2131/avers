"""Compare PET draft evidence ranking over two real, preloaded open archives."""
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
from ares.documents import parse_pmc_record
from ares.replay import verify_findings

TARGET = ("PMC11547433", "10.3390/ma17215208")
NEGATIVE = ("PMC10006951", "10.3390/polym15051122")
TREND = "Shredded PET coarse aggregate replacement effect on compressive strength of unreinforced concrete."
GAP = "Does replacing coarse aggregate with shredded PET reduce concrete compressive strength after 90 days of curing?"
EXPECTED = ("The compressive strength results show a clear decrease in strength "
            "as the percentage of PET replacement increases.")
POLICY = "compression-dose-trend-v1"


def load_article(path, identity):
    pmcid, doi = identity
    raw = path.read_bytes()
    record = parse_pmc_record(raw, pmcid)
    digest = sha256(raw).hexdigest()
    document = record["document"]
    if (record["study_id"].casefold() != doi
            or record["origin"] != "ncbi_oai_fulltext"
            or record["license_status"] != "https://creativecommons.org/licenses/by/4.0/"
            or document["envelope_identity"] != "matched" or document["identity_status"] != "matched"
            or document["original_sha256"] != digest):
        raise ValueError(f"Archive identity, permissions, or digest could not be verified for {pmcid}")
    return record, digest


def get(api, route):
    return api.get(route).raise_for_status().json()


def run_case(article, identity, questions):
    key = "w" * 40
    with TemporaryDirectory() as directory:
        app = create_app(Path(directory) / "test.sqlite", {"reviewer": key}, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + key}) as api:
            project = api.post("/projects", json={"name": "PET trend replay"}).raise_for_status().json()["id"]
            root = f"/projects/{project}"
            with app.state.storage.connect() as db:
                app.state.storage.add_source(db, project, article, "reviewer")

            buffer = BytesIO()
            pdf = Canvas(buffer, invariant=True)
            pdf.setFont("Helvetica", 9)
            for idx, sentence in enumerate((
                "The concrete experiment reports lower compressive strength as shredded PET replaces more coarse aggregate.",
                "The strength data show that the PET mixes remain weaker after 90 days of curing.",
            )):
                pdf.drawString(25, 700 - idx * 35, sentence)
            pdf.showPage()
            pdf.save()
            original = buffer.getvalue()
            upload = api.post(root + "/sources/pdf", params={"license_status": "CC0 case note"},
                              content=original, headers={"Content-Type": "application/pdf"})
            path = root + "/sources/" + upload.raise_for_status().json()["id"]
            draft = get(api, path + "/draft-excerpts")
            excerpts = [
                {**{k: item[k] for k in ("page", "start_offset", "end_offset")},
                 "source_digest": draft["source_digest"], "statement": question, "fingerprint": {"subject": "PET"}}
                for item, question in zip(draft["candidates"][:len(questions)], questions, strict=True)
            ]
            runs = api.post(path + "/draft-batch", json={"excerpts": excerpts, "external": False})
            runs = runs.raise_for_status().json()["runs"]
            for _ in questions:
                assert app.state.engine.run_once(), "Expected queued review did not run"
            assert api.get(path + "/original.pdf").raise_for_status().content == original

            reports = []
            for question, item in zip(questions, runs, strict=True):
                run = root + "/runs/" + item["run_id"]
                report = get(api, run + "/report")
                replay = verify_findings(get(api, run + "/replay.json"))
                citations = {citation["label"]: citation for citation in report["citations"]}
                hits = [
                    finding["statement"] == EXPECTED and citations[finding["citation"]]["study_id"] == TARGET[1]
                    for finding in report["findings"]
                ]
                offsets = [
                    [finding["start_offset"], finding["end_offset"]]
                    for finding, hit in zip(report["findings"], hits, strict=True) if hit
                ]
                assert all(article["text"][start:end] == EXPECTED for start, end in offsets)
                assert replay["match"] and report["assessment"] == "inconclusive"
                reports.append({
                    "pmcid": identity[0], "question": question, "assessment": report["assessment"],
                    "exact_target_citation": any(c["study_id"] == TARGET[1] and EXPECTED in c["quote"]
                                                 for c in citations.values()),
                    "first": bool(hits and hits[0]), "any": any(hits), "hit_offsets": offsets,
                    "replay_match": replay["match"], "original_identical": True,
                    "policy": report["execution"].get("finding_postprocessor"),
                    "backfill": report["retrieval"].get("compression_result_backfill"),
                })
            return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-archive", required=True, type=Path)
    parser.add_argument("--negative-archive", required=True, type=Path)
    parser.add_argument("--expect", choices=("baseline", "patched"), required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_ORCHESTRATION="langgraph")
    target, target_digest = load_article(args.target_archive, TARGET)
    negative, negative_digest = load_article(args.negative_archive, NEGATIVE)
    trend, gap = run_case(target, TARGET, (TREND, GAP))
    different, = run_case(negative, NEGATIVE, (TREND,))
    result = {"mode": "provided_corpus", "expected_build": args.expect,
              "archive_sha256": {TARGET[0]: target_digest, NEGATIVE[0]: negative_digest},
              "reports": {"trend": trend, "90_day_scope_control": gap, "different_material_control": different}}
    rendered = json.dumps(result, indent=2, sort_keys=True)
    print(rendered)
    if args.output:
        with args.output.open("x", encoding="utf-8") as handle:
            handle.write(rendered + "\n")
    assert not gap["any"] and gap["policy"] is None and gap["backfill"] is None
    assert not different["any"] and not different["exact_target_citation"] and different["backfill"] is None
    if args.expect == "patched":
        assert trend["exact_target_citation"] and trend["first"] and trend["any"]
        assert trend["policy"] == trend["backfill"] == POLICY
    else:
        assert not trend["exact_target_citation"] and not trend["any"] and trend["policy"] is None


if __name__ == "__main__":
    main()
