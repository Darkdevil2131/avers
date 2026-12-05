"""Replay one published materials table through ARES; not release acceptance."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares.api import create_app
from ares.documents import parse_pmc_record
from ares.replay import verify_findings
from scripts.pervious_curing_case import authored_note

DOI, PMC = "10.3390/ma14195678", "PMC8510005"
QUESTION = "What was the measured average thermal conductivity for sample 1P30 in sand-lime products with foam glass granulate?"


def probe(archive, *, reversed_claim=False):
    with TemporaryDirectory() as folder:
        token = "d" * 40
        app = create_app(Path(folder) / "test.sqlite", {"researcher": token}, auto_process=False)
        with TestClient(app, headers={"Authorization": "Bearer " + token}) as api:
            def get(path):
                return api.get(path).raise_for_status().json()

            def post(path, **kwargs):
                return api.post(path, **kwargs).raise_for_status().json()

            pid = post("/projects", json={"name": "Public materials development test"})["id"]
            project = f"/projects/{pid}"
            draft_direction = "higher" if reversed_claim else "lower"
            pdf = authored_note("Sample 1P30 sand-lime with 30 percent foam glass granulate "
                                f"had {draft_direction} average thermal conductivity than the control.")
            uploaded = post(project + "/sources/pdf", content=pdf,
                            headers={"Content-Type": "application/pdf"},
                            params={"license_status": "CC0 development note"})["id"]
            draft = project + "/sources/" + uploaded
            preview = get(draft + "/draft-excerpts")
            assert [s["id"] for s in get(project + "/sources")] == [uploaded]
            if archive:
                with app.state.storage.connect() as db:
                    app.state.storage.add_source(db, pid, archive, "researcher")
            excerpt = preview["candidates"][0]
            claim = post(draft + "/draft-claims", json={
                **{k: excerpt[k] for k in ("page", "start_offset", "end_offset")},
                "source_digest": preview["source_digest"],
                "fingerprint": {"subject": "sand-lime products", "outcome": "thermal conductivity",
                                "conditions": "granulated foam glass, sample 1P30, 30 percent"},
            })["id"]
            job = post(project + "/runs", json={"mode": "evidence_only", "claim_id": claim, "question": QUESTION,
                                               "external": archive is None, "crossref": archive is None})
            assert job["status"] == "queued" and app.state.engine.run_once()
            run = project + "/runs/" + job["id"]
            report = get(run + "/report")
            assert report["assessment"] == "inconclusive"
            assert verify_findings(get(run + "/replay.json"))["match"]
            assert api.get(draft + "/original.pdf").raise_for_status().content == pdf
            for query in report["collection"]["queries"]:
                assert not any(x in query["query"].lower() for x in (DOI, PMC.lower(), "0.249", "0.244"))
            steps = report["evidence_next_steps"]
            hits = [s for s in steps if s["code"] in {"verify_sample_table_average", "verify_sample_control_comparison"}]
            comparison_verified = False
            if hits:
                item, = hits
                pointer = item["table_cell"]
                source, = [c for c in report["citations"] if c["label"] in item["citations"]]
                assert source["study_id"] == DOI and source["source_trace"]["original_verified"]
                assert (pointer["table"], pointer["sample"], pointer["row"], pointer["column"],
                        pointer["value"], pointer["unit"]) == ("Table 3", "1P30", 10, 3, "0.249", "W/(m·K)")
                raw = api.get(run + "/sources/" + source["source_id"] + "/original").raise_for_status().content
                assert sha256(raw).hexdigest() == pointer["archive_sha256"]
                if item["code"] == "verify_sample_control_comparison":
                    pair = item["table_comparison"]
                    control = pair["control"]
                    assert pair["opposite_to_draft_wording"] is reversed_claim
                    assert (control["sample"], control["table_id"], control["row"], control["column"],
                            control["value"], pair["relation"]) == ("WP", pointer["table_id"], 2, 3, "0.528", "lower")
                    from ares.documents import parse_jats
                    original = (parse_pmc_record if source["origin"] == "ncbi_oai_fulltext" else parse_jats)(raw, PMC)
                    document = original["text"]
                    label = pair["control_designation"]
                    method = pair["method"]
                    assert "marked as WP" in document[label["start_offset"]:label["end_offset"]]
                    assert "plate apparatus" in document[method["start_offset"]:method["end_offset"]]
                    comparison_verified = True
            else:
                assert any(s["code"] == "sample_table_average_unresolved" for s in steps)
            return {"mode": "provided_archive" if archive else "live_discovery", "assessment": report["assessment"],
                    "matched_exact_cell": bool(hits), "comparison_verified": comparison_verified,
                    "draft_direction": draft_direction, "steps": steps, "collection": report["collection"],
                    "original_draft_unchanged": True, "findings_replay_matched": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Official PMC OAI JATS record for the controlled replay.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reversed-claim", action="store_true")
    args = parser.parse_args()
    os.environ["ARES_LEXICAL_ONLY"] = "1"
    archive = parse_pmc_record(args.archive.read_bytes(), PMC) if args.archive else None
    if archive:
        assert archive["study_id"] == DOI
        assert archive["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    result = probe(archive, reversed_claim=args.reversed_claim)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result["mode"], result["assessment"], "exact_cell=", result["matched_exact_cell"], "comparison=", result["comparison_verified"])
    if archive:
        assert result["matched_exact_cell"] and result["comparison_verified"]


if __name__ == "__main__":
    main()
