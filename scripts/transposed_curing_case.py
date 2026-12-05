"""Development replay of measured pervious-concrete strength from Table 6."""
import argparse
import json
import os
from pathlib import Path

from ares.documents import parse_pmc_record
from scripts.pervious_curing_case import run_case

DOI = "10.3390/ma16155222"
PMC = "PMC10419802"
MIX = "Pervious concrete mix J4 with recycled coarse aggregate and polymer fibers"
QUESTION = "Pervious concrete recycled coarse aggregate polymer fibers J4 compressive strength curing"
CLAIMS = {
    "correct": (MIX, 28, "21.1"),
    "wrong_age": (MIX, 28, "23.2"),
    "unmeasured": (MIX, 90, "21.1"),
    "other_mix": (MIX.replace("J4", "J5"), 28, "21.1"),
}


def exact_cells(finding, citation, case):
    if case not in {"correct", "wrong_age"}:
        return False
    table = citation.get("curing_table", {})
    return (
        table.get("id") == "materials-16-05222-t006" and table.get("specimen") == "J4"
        and table["values"].get("28") == {"value": "21.1", "row": 4, "column": 6}
        and table["values"].get("56") == {"value": "23.2", "row": 5, "column": 6}
        and finding["measurements"] == ["21.1 MPa"] and finding["statement"] == citation["quote"]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    if any(case not in CLAIMS for case in args.cases):
        parser.error("Unknown case")
    archive = parse_pmc_record(args.archive.read_bytes(), PMC) if args.archive else None
    if archive:
        assert archive["study_id"] == DOI and archive["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
    os.environ["ARES_LEXICAL_ONLY"] = "1"
    results = []
    for case in args.cases or CLAIMS:
        result = run_case(case, archive, claims=CLAIMS, question=QUESTION, doi=DOI, pmc=PMC,
                          gold_numbers=("21.1", "23.2"), matches=exact_cells)
        results.append(result)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
        print(case, result["mode"], result["exact_28_day_first"], result["target_archive_in_report_manifest"],
              [a["code"] for a in result["reviewer_actions"]], flush=True)
        if archive:
            assert result["assessment"] == "inconclusive"
            if case in {"correct", "wrong_age"}:
                assert result["exact_28_day_first"] and result["target_archive_in_report_manifest"]
                actions = [a for a in result["reviewer_actions"] if a["code"] == "verify_curing_age"]
                assert bool(actions) == (case == "wrong_age")
            else:
                assert not any(c.get("curing_table") for c in result["citations"])


if __name__ == "__main__":
    main()
