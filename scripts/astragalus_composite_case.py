"""Development check on a real open experiment, with separate discovery and archive modes."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

import httpx
from reportlab.pdfgen.canvas import Canvas

from ares.database import Database
from ares.documents import parse_pmc_record
from ares.replay import verify_findings
from scripts.wasp39b_draft_case import text_of, wait_for_report

DOI = "10.3390/molecules27217373"
PMCID = "PMC9656025"
QUESTION = "Astragalus residue polylactic acid composite fused deposition printing tensile and flexural strength"
CLAIMS = {
    "correct": "The Astragalus residue PLA composite showed a tensile strength of 17.46 MPa.",
    "swap": "The Astragalus residue PLA composite showed a tensile strength of 97.60 MPa.",
    "gap": "The Astragalus residue PLA composite showed a tensile strength of 17.46 MPa after 90 days of outdoor exposure.",
}
CONTEXT = {
    "subject": "Astragalus",
    "variable": "tensile strength",
    "outcome": "tensile strength",
    "units": "MPa",
    "population_or_material": "Astragalus residue PLA composite, sample 1",
    "conditions": "100% filling density, 45° deposition angle, 50 mm/s printing speed, 200 °C printing temperature, 0.2 mm printing layer thickness",
    "study_design": "measured specimen strength under controlled fabrication conditions",
    "measurement": "ASTM D 638-2010 tensile testing, 10 mm/min",
    "timeframe": "specimens conditioned at 23 °C and 45% relative humidity",
}
OUTDOOR = "Obtain a paired 90-day outdoor weathering dataset for the same PLA/ROA formulation and printing settings, and retest per ASTM D 638-2010."


def exact(text):
    return all(value in text.casefold() for value in (
        "sample no. 1", "tensile strength", "flexural strength", "17.46 mpa", "97.60 mpa",
    ))


def original_pdf():
    stream = BytesIO()
    pdf = Canvas(stream, invariant=True)
    for claim in CLAIMS.values():
        pdf.setFont("Helvetica", 9)
        pdf.drawString(30, 725, claim)
        pdf.showPage()
    pdf.save()
    return stream.getvalue()


def run(args):
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    keys = json.loads(os.environ["ARES_CREDENTIALS"])
    with httpx.Client(base_url=args.api, headers={"Authorization": "Bearer " + keys["fixture"]}, timeout=30) as api:
        def get(path):
            return api.get(path).raise_for_status().json()

        def post(path, **kwargs):
            return api.post(path, **kwargs).raise_for_status().json()

        project_id = post("/projects", json={"name": "Open composite development case"})["id"]
        root = "/projects/" + project_id
        assert get(root + "/sources") == []
        original = original_pdf()
        source = post(root + "/sources/pdf", content=original, headers={"Content-Type": "application/pdf"},
                      params={"title": "Composite claim review note", "license_status": "CC0 development note"})
        draft = root + "/sources/" + source["id"]
        preview = get(draft + "/draft-excerpts")
        if args.archive:
            record = parse_pmc_record(args.archive.read_bytes(), PMCID)
            assert record["study_id"] == DOI and record["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
            with Database(args.database).connect() as db:
                Database(args.database).add_source(db, project_id, record, "fixture")
        else:
            assert [row["id"] for row in get(root + "/sources")] == [source["id"]]

        expected = set(CLAIMS.values())
        suggested = {item["quote"] for item in preview["candidates"] if item["suggested_claim"]}
        result = {"mode": "provided_corpus" if args.archive else "discovery", "project": root, "draft": draft,
                  "suggested": len(expected & suggested), "annotated": len(expected),
                  "extra_suggestions": sorted(suggested - expected), "results": {}}
        def save():
            (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        save()
        for name, claim in CLAIMS.items():
            passage = next(row for row in preview["candidates"] if row["quote"] == claim)
            context = dict(CONTEXT)
            if name == "gap":
                context["timeframe"] = "after 90 days of outdoor exposure"
            link = post(draft + "/draft-claims", json={**{k: passage[k] for k in ("page", "start_offset", "end_offset")},
                        "source_digest": preview["source_digest"], "fingerprint": context})
            run_id = post(root + "/runs", json={"claim_id": link["id"], "external": not args.archive,
                          "crossref": not args.archive, "mode": "evidence_only", "question": QUESTION})["id"]
            report = wait_for_report(api, root, run_id, timeout=240)
            route = root + "/runs/" + run_id
            assert report["execution"]["orchestration_stages"]
            for query in report["collection"]["queries"]:
                assert not any(term in query["query"] for term in (PMCID, DOI, "97.60", "17.46", "outdoor exposure"))
            snapshot = get(route + "/replay.json")
            assert verify_findings(snapshot)["match"]
            (output / f"{name}-replay.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
            source_rows = get(root + "/sources")
            by_label = {row["label"]: row for row in report["citations"]}
            flags = [f for f in report["evidence_next_steps"] if f["code"] == "verify_reported_outcome"]
            hits = [name != "gap" and by_label[f["citation"]]["study_id"] == DOI and exact(f["statement"])
                    for f in report["findings"]]
            result["results"][name] = {
                "claim_id": link["id"], "run_id": run_id, "assessment": report["assessment"], "first": bool(hits and hits[0]), "any": any(hits),
                "exact_citation": any(r["study_id"] == DOI and exact(r["quote"]) for r in report["citations"]),
                "citations": report["citations"], "findings": report["findings"], "swap_flags": flags,
                "condition_flags": [f for f in report["evidence_next_steps"] if f["code"] == "unmatched_measurement_condition"],
                "collection": report["collection"], "retrieval": report["retrieval"],
                "target_sources": [{"id": r["id"], "origin": r["origin"]} for r in source_rows if DOI in r["url"] or PMCID in r["url"]],
            }
            assert report["assessment"] == "inconclusive"
            save()
        packet = get(draft + "/draft-packet")
        result.update(selected=len(packet["items"]), completed=sum(item["status"] == "completed" for item in packet["items"]))
        assert api.get(draft + "/original.pdf").raise_for_status().content == original
        assert api.get(draft + "/original.pdf", headers={"Authorization": "Bearer " + keys["outsider"]}).status_code == 404
        result["original_identical"] = True
        (output / "original.pdf").write_bytes(original)
        swap = next(item for item in packet["items"] if item["draft_quote"] == CLAIMS["swap"])
        gap = next(item for item in packet["items"] if item["draft_quote"] == CLAIMS["gap"])
        candidate = next((row for row in swap["revision_candidates"] if exact(row["quote"])), None)
        result["revised_export"] = False
        if candidate:
            flags = [f for f in swap["report"]["evidence_next_steps"] if f["code"] == "verify_reported_outcome"]
            assert len(flags) == 1 and "Table 1" in flags[0]["observed"]
            cited = next(row for row in result["results"]["swap"]["citations"] if row["label"] in flags[0]["citations"])
            assert any(row.get("quote") == cited["quote"] for row in swap["report"]["citations"])
            assert any(f["code"] == "unmatched_measurement_condition" for f in gap["report"]["evidence_next_steps"])
            run_route = f"{root}/runs/{swap['run_id']}"
            manifest = get(run_route + "/report")["source_manifest"]
            descriptor = next(item["original"] for item in manifest if item["source_id"] == cited["source_id"])
            archived = api.get(f"{run_route}/sources/{cited['source_id']}/original").raise_for_status().content
            assert sha256(archived).hexdigest() == descriptor["sha256"]
            (output / "cited-source.xml").write_bytes(archived)
            revision = api.post(draft + "/draft-revision.pdf", json={"source_digest": preview["source_digest"],
                                "changes": [{"claim_id": swap["claim_id"], "candidate_id": candidate["id"]}],
                                "follow_ups": {gap["claim_id"]: OUTDOOR}}).raise_for_status().content
            revised_text = text_of(revision)
            assert "Change record" in revised_text and exact(revised_text) and OUTDOOR in revised_text
            assert "The draft value matches the flexural strength cell" in revised_text
            assert api.get(draft + "/original.pdf").raise_for_status().content == original
            (output / "revised.pdf").write_bytes(revision)
            result["revised_export"] = True
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:3032")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    if bool(args.archive) != bool(args.database):
        parser.error("--archive and --database must be used together on a disposable database")
    run(args)
