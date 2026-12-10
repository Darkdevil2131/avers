"""Measure reference-paper discovery and exact curing-age evidence separately.

This is a public development transfer case, not release acceptance.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import BaseHandler

from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from ares.api import create_app
from ares.documents import parse_pmc_record
from ares.providers import EuropePMC
from ares.replay import verify_findings

DOI = "10.3390/ma17143408"
PMC = "PMC11277989"
QUESTION = "Pervious concrete waste plastic fibers bulk volume cube compressive strength curing without silica fume or fly ash"
MIX = "Pervious concrete with 0.2% plastic fibers and no silica fume or fly ash"
CONTROL = "Pervious concrete control mix without plastic fibers, silica fume or fly ash"
CLAIMS = {
    "correct": (MIX, 28, "30.0"),
    "wrong_age": (MIX, 28, "31.9"),
    "unmeasured": (CONTROL, 90, "28.8"),
}


def expected_span(text, case):
    """Count exact 28-day prose; do not count a stand-alone number or abstract."""
    if case == "unmeasured":
        return False
    text = " ".join(text.casefold().split())
    exact_28d = (
        re.search(r"\b28\s+days\b", text)
        and "compressive strength" in text
        and re.search(r"\b30\.0\s*mpa\s+for\s+the\s+mix\s+with\s+plastic\s+fibers\s+pc_fpp_0\.2\s*%", text)
    )
    # For the wrong-age claim count an exact 28-day counterexample;
    # report whether a finding also binds 31.9 MPa to 90 days separately.
    return bool(exact_28d)


def authored_note(statement):
    stream = BytesIO()
    pdf = Canvas(stream, invariant=True)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(20, 715, statement)
    pdf.save()
    return stream.getvalue()


class EuropePMCWithoutXml(EuropePMC):
    """Inject a transport failure for Europe PMC XML in the live probe."""

    def __init__(self):
        super().__init__()
        self.opener.add_handler(EuropePMCXmlOutage())


class EuropePMCXmlOutage(BaseHandler):
    def https_request(self, request):
        if request.host == "www.ebi.ac.uk" and request.full_url.endswith("/fullTextXML"):
            raise URLError("Simulated Europe PMC XML endpoint outage")
        return request


def run_case(case, archive, *, provider=None, claims=CLAIMS, question=QUESTION, doi=DOI, pmc=PMC,
             gold_numbers=("28.8", "30.0", "31.9"), matches=None):
    material, age, value = claims[case]
    original = authored_note(f"{material} had a compressive strength of {value} MPa at {age} days.")
    key, second_key = "a" * 40, "b" * 40
    with TemporaryDirectory() as directory:
        app = create_app(Path(directory) / "ares.sqlite", {"researcher": key, "outsider": second_key},
                         auto_process=False, provider=provider)
        with TestClient(app, headers={"Authorization": "Bearer " + key}) as api:
            def get(path):
                return api.get(path).raise_for_status().json()

            def post(path, **kwargs):
                return api.post(path, **kwargs).raise_for_status().json()

            pid = post("/projects", json={"name": "Open pervious concrete development transfer"})["id"]
            project = f"/projects/{pid}"
            assert not get(project + "/sources")
            upload = post(project + "/sources/pdf", content=original,
                          headers={"Content-Type": "application/pdf"},
                          params={"title": "Curing review", "license_status": "CC0 development note"})
            draft = project + "/sources/" + upload["id"]
            preview = get(draft + "/draft-excerpts")
            assert len(preview["candidates"]) == 1
            excerpt = preview["candidates"][0]
            assert [row["id"] for row in get(project + "/sources")] == [upload["id"]]
            if archive:
                with app.state.storage.connect() as db:
                    app.state.storage.add_source(db, pid, archive, "fixture")
            claim = post(draft + "/draft-claims", json={
                **{k: excerpt[k] for k in ("page", "start_offset", "end_offset")},
                "source_digest": preview["source_digest"],
                "fingerprint": {"subject": "pervious concrete", "outcome": "compressive strength",
                                "conditions": material, "units": "MPa", "timeframe": f"{age} days"},
            })
            job = post(project + "/runs", json={"claim_id": claim["id"], "mode": "evidence_only",
                                               "question": question, "external": archive is None,
                                               "crossref": archive is None})
            assert job["status"] == "queued" and app.state.engine.run_once()
            run = project + "/runs/" + job["id"]
            report = get(run + "/report")
            assert verify_findings(get(run + "/replay.json"))["match"]
            assert api.get(draft + "/original.pdf").raise_for_status().content == original
            outsider = api.get(draft + "/original.pdf", headers={"Authorization": "Bearer " + second_key})
            assert outsider.status_code == 404
            packet = api.get(draft + "/draft-packet.pdf").raise_for_status()
            assert packet.content.startswith(b"%PDF-")
            for query in report["collection"]["queries"]:
                assert not any(v in query["query"].lower() for v in (doi, pmc.lower(), *gold_numbers))
            target_ids = {c["source_id"] for c in report["citations"] if c["study_id"] == doi}
            target = [s for s in report["source_manifest"] if s["source_id"] in target_ids]
            for source in target:
                if source.get("original"):
                    path = run + "/sources/" + source["source_id"] + "/original"
                    assert sha256(api.get(path).raise_for_status().content).hexdigest() == source["original"]["sha256"]
            citations = {c["label"]: c for c in report["citations"]}
            findings = report["findings"]
            hits = [citations[f["citation"]]["study_id"] == doi and (
                matches(f, citations[f["citation"]], case) if matches else expected_span(f["statement"], case))
                for f in findings]
            return {"case": case, "mode": "provided_archive" if archive else "discovery",
                    "target_in_report_manifest": bool(target),
                    "target_archive_in_report_manifest": any(s.get("original") for s in target),
                    "target_origins_in_project": [s["origin"] for s in get(project + "/sources")
                                                  if doi in s["url"] or pmc in s["url"]],
                    "assessment": report["assessment"], "exact_28_day_first": bool(hits and hits[0]),
                    "exact_28_day_any": any(hits), "observations": findings, "citations": list(citations.values()),
                    "reviewer_actions": report["evidence_next_steps"], "collection": report["collection"],
                    "original_preserved": True, "outsider_denied": True, "replay_match": True,
                    "packet_pdf_generated": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--expect-table-fix", action="store_true",
                        help="Verify the known three-case development behavior in provided-archive mode.")
    parser.add_argument("--simulate-xml-outage", action="store_true",
                        help="Block Europe PMC XML only. Assert fresh recovery via official NCBI JATS.")
    parser.add_argument("--expect-unreported-control", action="store_true",
                        help="Require the original no-fiber 90-day unavailable cell and abstention.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("cases", nargs="*", metavar="CASE")
    args = parser.parse_args()
    if any(case not in CLAIMS for case in args.cases):
        parser.error("Choose from: " + ", ".join(CLAIMS))
    if args.expect_table_fix and args.archive is None:
        parser.error("--expect-table-fix requires a verified --archive")
    if args.simulate_xml_outage and (args.archive or (args.cases != ["wrong_age"]
                                      and not (args.expect_unreported_control and args.cases == ["unmeasured"]))):
        parser.error("--simulate-xml-outage requires the unseeded wrong_age or strict unmeasured case")
    if args.expect_unreported_control and args.cases != ["unmeasured"]:
        parser.error("--expect-unreported-control requires the unmeasured case")
    os.environ["ARES_LEXICAL_ONLY"] = "1"
    archive = parse_pmc_record(args.archive.read_bytes(), PMC) if args.archive else None
    if archive:
        assert archive["study_id"] == DOI and archive["document"]["identity_status"] == "matched"
        assert archive["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    reports = []
    for case in args.cases or CLAIMS:
        provider = EuropePMCWithoutXml() if args.simulate_xml_outage else None
        result = run_case(case, archive, provider=provider)
        if args.simulate_xml_outage:
            result["simulated_outage"] = "Europe PMC fullTextXML transport"
        reports.append(result)
        if args.expect_table_fix:
            table_rows = [c["curing_table"] for c in result["citations"] if c.get("curing_table")]
            actions = [a for a in result["reviewer_actions"] if a["code"] == "verify_curing_age"]
            assert result["assessment"] == "inconclusive", "No automatic scientific verdict expected"
            if case == "unmeasured":
                assert not table_rows and not actions
            else:
                assert result["exact_28_day_first"] and len(table_rows) == 1
                assert result["target_archive_in_report_manifest"]
                assert table_rows[0]["archive_sha256"] == archive["document"]["original_sha256"]
                assert table_rows[0]["values"]["28"] == {"value": "30.0", "column": 3}
                assert table_rows[0]["values"]["90"] == {"value": "31.9", "column": 4}
                assert bool(actions) == (case == "wrong_age")
        args.output.write_text(json.dumps(reports, ensure_ascii=False, indent=2) + "\n")
        if args.expect_unreported_control:
            assert result["assessment"] == "inconclusive" and result["target_archive_in_report_manifest"]
            assert not result["exact_28_day_any"]
            gap, = [a for a in result["reviewer_actions"] if a["code"] == "verify_unreported_control_age"]
            assert not any(a["code"] == "verify_curing_age" for a in result["reviewer_actions"])
            cell = gap["table_cell"]
            assert (cell["table"], cell["sample"], cell["age_days"], cell["row"], cell["column"],
                    cell["reported_marker"]) == ("Table 3", "Ref. PC_FPP_0%", 90, 3, 4, "n.a.")
            source, = [c for c in result["citations"] if c["label"] in gap["citations"]]
            assert source["study_id"] == DOI and source["source_trace"]["archive_sha256"] == cell["archive_sha256"]
        if args.simulate_xml_outage:
            assert result["collection"].get("table_archive") == {
                "pmcid": PMC, "provider": "NCBI PMC OAI", "status": "collected",
            }, "The discovered target did not upgrade from BioC to official JATS"
            assert result["target_archive_in_report_manifest"]
            if case == "wrong_age":
                assert result["exact_28_day_first"]
                assert any(a["code"] == "verify_curing_age" for a in result["reviewer_actions"])
        print({k: v for k, v in reports[-1].items()
               if k in ("case", "mode", "target_origins_in_project", "assessment",
                        "exact_28_day_first", "exact_28_day_any")}, flush=True)


if __name__ == "__main__":
    main()
