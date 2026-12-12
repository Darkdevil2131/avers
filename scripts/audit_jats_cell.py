"""Offline review of one literal, scoped measurement in an approved PMC OAI archive."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from ares.documents import parse_pmc_record

_VALUE = re.compile(r"[+−-]?\s*\d+(?:\.\d+)?(?:\s*±\s*\d+(?:\.\d+)?)?")


def locate(table, *, row, headers, unit):
    """Require a unique row label and full header path on a bounded rectangular grid."""
    if not row or not headers or not all(headers) or not unit:
        return None
    grid = {}
    data = []
    width = None
    for i, physical in enumerate(table["rows"], 1):
        if not physical or i > 200 or any(c["text_truncated"] for c in physical):
            return None
        heading = all(c["header"] for c in physical)
        if heading and data:
            return None
        if not heading:
            data.append(i)
        column = 1
        for j, cell in enumerate(physical, 1):
            while (i, column) in grid:
                column += 1
            if not all(re.fullmatch("[1-9][0-9]?", cell[k]) for k in ("rowspan", "colspan")):
                return None
            height, span = int(cell["rowspan"]), int(cell["colspan"])
            if column + span > 65 or height > 8 or (not heading and height != 1):
                return None
            for r in range(i, i + height):
                for c in range(column, column + span):
                    if (r, c) in grid:
                        return None
                    grid[r, c] = (i, j, cell["text"])
            column += span
        width = width or column - 1
        if column - 1 > width or any((i, c) not in grid for c in range(1, width + 1)):
            return None
    if not data or data[0] == 1 or any(r > len(table["rows"]) or c > width for r, c in grid):
        return None
    matches = [i for i in data if grid[i, 1][2] == row]
    if len(matches) != 1:
        return None
    i, = matches
    targets = {}
    for c in range(2, width + 1):
        path = list(dict.fromkeys(grid[r, c] for r in range(1, data[0])))
        if [h[2] for h in path] == headers:
            targets[grid[i, c]] = path
    if len(targets) != 1:
        return None
    (r, j, value), path = next(iter(targets.items()))
    if j == 1 or r != i or not _VALUE.fullmatch(value):
        return None
    # A merged body cell crossing different metrics is not a unique measurement.
    for c in range(1, width + 1):
        if grid[i, c][:2] == (r, j) and list(dict.fromkeys(grid[a, c] for a in range(1, data[0]))) != path:
            return None
    unit_in_header = any(f"[{unit}]" in h or f"({unit})" in h for h in headers)
    if not unit_in_header and f"({headers[-1]}, {unit})" not in table["caption"]:
        return None
    return {"table_id": table["id"], "label": table["label"], "caption": table["caption"],
            "physical_row": i, "physical_column": j, "row_label": row,
            "header_cells": path, "value": value, "unit": unit, "review_required": True}


def audit(raw, *, pmcid, archive_sha256, label, caption, **scope):
    if hashlib.sha256(raw).hexdigest() != archive_sha256:
        raise ValueError("Original hash mismatch")
    source = parse_pmc_record(raw, pmcid)
    doc = source["document"]
    tables = [t for t in doc["tables"] if t["label"] == label]
    if (not doc["tables_bounded"] and len(tables) == 1 and caption and len(caption) < 2000
            and tables[0]["caption"] == caption and doc["identity_status"] == "matched"):
        cell = locate(tables[0], **scope)
        if cell:
            return dict(cell, status="candidate", study=source["study_id"], pmcid=pmcid,
                        archive_sha256=archive_sha256,
                        text_sha256=hashlib.sha256(source["text"].encode()).hexdigest())
    return {"status": "inconclusive", "action": "Check row, header, unit and conditions in the original table."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    with args.archive.open("rb") as stream:
        print(json.dumps(audit(stream.read(4_000_001), **json.loads(args.request.read_bytes())), indent=2))
