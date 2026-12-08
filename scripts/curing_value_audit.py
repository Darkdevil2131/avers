"""Check numeric draft warnings against either of two real open-access JATS tables."""
import argparse
import json
import os
from pathlib import Path

from ares.documents import parse_pmc_record
from scripts import pervious_curing_case as ordinary, transposed_curing_case as transposed

CASES = ("wrong_value", "correct", "rounded", "wrong_age", "unmeasured")
CODES = {"verify_reported_curing_value", "verify_curing_age"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use the official JATS rather than live discovery.")
    parser.add_argument("--study", choices=("ordinary", "transposed"), default="ordinary")
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    if any(case not in CASES for case in args.cases):
        parser.error("Choose from " + ", ".join(CASES))

    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_CLAIM_REVIEW="off")
    case_study = ordinary if args.study == "ordinary" else transposed
    if case_study is ordinary:
        value, rounded, column = "30.0", "30.04", 3
        table_id, row = "materials-17-03408-t003", 4
    else:
        value, rounded, column = "21.1", "21.14", 6
        table_id, row = "materials-16-05222-t006", 4
    archive = parse_pmc_record(args.archive.read_bytes(), case_study.PMC) if args.archive else None
    if archive:
        assert archive["study_id"] == case_study.DOI and archive["document"]["identity_status"] == "matched"
        assert archive["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    claims = {**case_study.CLAIMS, "wrong_value": (case_study.MIX, 28, "40.0"),
              "rounded": (case_study.MIX, 28, rounded)}
    for case in args.cases or CASES:
        result = ordinary.run_case(case, archive, claims=claims, question=case_study.QUESTION,
                                   doi=case_study.DOI, pmc=case_study.PMC,
                                   gold_numbers=(value, rounded, "40.0"))
        actions = [a for a in result["reviewer_actions"] if a["code"] in CODES]
        citations = [c for c in result["citations"] if c["study_id"] == case_study.DOI and c.get("curing_table")]
        assert result["assessment"] == "inconclusive"
        print(json.dumps({"case": case, "paper": case_study.DOI, "mode": result["mode"],
                          "archive": result["target_archive_in_report_manifest"], "actions": actions,
                          "replay": result["replay_match"]}), flush=True)
        if case == "unmeasured":
            assert not actions and not citations
            continue
        assert len(citations) == 1 and result["target_archive_in_report_manifest"]
        citation, = citations
        table = citation["curing_table"]
        cell = table["values"]["28"]
        assert table["id"] == table_id and cell["value"] == value and cell["column"] == column
        assert cell.get("row", table.get("row")) == row
        if case == "wrong_value":
            assert len(actions) == 1 and actions[0]["code"] == "verify_reported_curing_value"
            assert actions[0]["citations"] == [citation["label"]]
            assert f"{value} MPa" in actions[0]["observed"] and "40.0 MPa" in actions[0]["observed"]
            assert actions[0]["target"] == f"{table_id}, logical row {row}, column {column}"
        else:
            assert [a["code"] for a in actions] == (["verify_curing_age"] if case == "wrong_age" else [])


if __name__ == "__main__":
    main()
