"""Check genuine materials evidence from archived PMC OAI JATS through the draft worker."""
import argparse
from io import BytesIO
import json
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from ares.api import create_app
from ares.documents import parse_pmc_record

CASES = [
    ("latex-conditioning-duration-first", "PMC7918373",
     "The latex cobinder study describes pretest conditioning for dried coating layers.",
     "What conditioning temperature and relative humidity were used for dried coating layers in the latex cobinder study?"),
    ("tps-pbat-conditioning-prior-to-testing", "PMC12939795",
     "The film study reports conditioning before mechanical testing.",
     "What conditioning temperature and relative humidity were used for TPS and PBAT film strips before mechanical testing?"),
    ("paint-lab-tolerances", "PMC11052362",
     "The coating performance methods describe laboratory test conditions.",
     "What testing temperature and relative humidity were used for the coating performance tests under laboratory conditions?"),
]


def draft_pdf(sentence):
    out = BytesIO()
    doc = canvas.Canvas(out)
    doc.drawString(35, 740, sentence)
    doc.save()
    return out.getvalue()


def main(archive_dir, *, require_exact=False):
    labels = {row["id"]: row for row in json.loads(
        (Path(__file__).resolve().parents[1] / "benchmarks/materials_exposure.json").read_text())["cases"]}
    records = {}
    for name, pmcid, _, _ in CASES:
        path = archive_dir / (pmcid + ".xml")
        original = path.read_bytes()
        parsed = parse_pmc_record(original, pmcid)
        # JATS text rendering flattens the single annotated superscript
        # (<sup>2</sup>) to plain 2; preserve original extracted offsets.
        annotation = labels[name]["text"].replace("cm²", "cm2")
        start = parsed["text"].find(annotation)
        if start < 0:
            raise ValueError(f"Missing annotated original methods sentence: {pmcid}")
        records[pmcid] = (original, parsed, start, start + len(annotation))
    auth = {"reviewer": "r" * 40, "outsider": "o" * 40}
    rows = []
    with TemporaryDirectory() as work:
        app = create_app(Path(work) / "materials.db", auth, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + auth["reviewer"]}) as api:
            project = api.post("/projects", json={"name": "Materials evidence walkthrough"}).raise_for_status().json()["id"]
            archives = {}
            with app.state.engine.database.connect() as db:
                for pmcid, (raw, parsed, _, _) in records.items():
                    sid = app.state.engine.database.add_source(db, project, parsed, "reviewer")
                    archives[sid["id"]] = raw
            root = f"/projects/{project}"
            for name, pmcid, original_text, question in CASES:
                _, parsed, expected_start, expected_end = records[pmcid]
                draft = draft_pdf(original_text)
                uploaded = api.post(root + "/sources/pdf", params={"license_status": "CC0 walkthrough note"},
                                    headers={"Content-Type": "application/pdf"}, content=draft).raise_for_status().json()
                path = root + "/sources/" + uploaded["id"]
                preview = api.get(path + "/draft-excerpts").raise_for_status().json()
                [excerpt] = preview["candidates"]
                pick = {key: excerpt[key] for key in ("page", "start_offset", "end_offset")}
                pick.update(statement=question, source_digest=preview["source_digest"])
                queued = api.post(path + "/draft-batch", json={"excerpts": [pick], "external": False}).raise_for_status().json()
                rid = queued["runs"][0]["run_id"]
                assert app.state.engine.run_once()
                run = f"{root}/runs/{rid}"
                report = api.get(run + "/report").raise_for_status().json()
                draft_citations = [c["source_id"] for c in report["citations"] if c["origin"] == "user_pdf"]
                if report["retrieval"].get("project_draft_inputs_excluded"):
                    assert not draft_citations
                comparisons = report["evidence_comparison"]
                by_label = {row["label"]: row for row in report["citations"]}

                def matches(finding):
                    c = by_label[finding["citation"]]
                    return (c["url"] == parsed["url"] and finding["start_offset"] <= expected_start
                            and finding["end_offset"] >= expected_end)

                exact = [matches(finding) for finding in report["findings"]]
                if require_exact:
                    assert exact and exact[0], f"Missing exact first methods finding: {name}"
                contained = any(c["url"] == parsed["url"] and c["start_offset"] <= expected_start
                                and c["end_offset"] >= expected_end for c in report["citations"])
                values = [{field: value["value"] for field, value in finding["reported_exposure"].items()}
                          for finding, hit in zip(report["findings"], exact, strict=True) if hit]
                if labels[name]["expected"] == {}:
                    assert all(not fields for fields in values), "A tolerance was converted to a point estimate"
                else:
                    assert all(fields == labels[name]["expected"] for fields in values)
                archive_verified = []
                for c in report["source_manifest"]:
                    sid = c["source_id"]
                    if sid not in archives or not c["original"]:
                        continue
                    route = f"{run}/sources/{sid}/original"
                    assert api.get(route).raise_for_status().content == archives[sid]
                    assert api.get(route, headers={"Authorization": "Bearer " + auth["outsider"]}).status_code == 404
                    archive_verified.append(c["url"])
                pdf = api.get(path + "/draft-packet.pdf").raise_for_status().content
                assert "Claims shown: 1" in " ".join(check_output(["pdftotext", "-", "-"], input=pdf).decode().split())
                assert api.get(path + "/original.pdf").raise_for_status().content == draft
                assert report["assessment"] == "inconclusive"
                rows.append({"claim": name, "pmcid": pmcid, "archive_sha256": parsed["document"]["original_sha256"],
                             "license": parsed["license_status"], "full_methods_span_retrieved": contained,
                             "exact_first_finding": bool(exact and exact[0]), "exact_any_finding": any(exact),
                             "matching_findings_extracted_values": values, "required_stage": comparisons["required_stage"],
                             "lab_test_backfill": report["retrieval"].get("lab_test_backfill"),
                             "unreviewed_assessment": report["assessment"], "original_archives_verified": archive_verified,
                             "other_draft_citations": len(draft_citations),
                             "report_citations": [c["url"] for c in report["citations"]]})
    print(json.dumps({"scope": "Known-paper development; real JATS archives, no discovery or verdict validation", "cases": rows}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive_dir", type=Path, help="Directory containing PMC<number>.xml OAI records")
    parser.add_argument("--require-exact", action="store_true", help="Fail if any exact methods span is not the first finding")
    args = parser.parse_args()
    main(args.archive_dir, require_exact=args.require_exact)
