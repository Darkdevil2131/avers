"""Score locked ARES release records offline; never supply gold to the worker."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from math import sqrt
from pathlib import Path
import re

DOMAINS = ("space", "medicine", "technology")
STANCES = ("support", "contradiction", "insufficient")
MODES = ("discovery", "provided_corpus")
IDENTITY = (
    "canonical_study_id", "source_url", "source_archive_sha256",
    "extracted_text_sha256", "extractor_revision",
)
HASH = re.compile(r"[0-9a-f]{64}")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def timestamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Timestamps must have an explicit UTC offset")
    return result


def locked_rows(path, expected):
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError(f"Manifest hash mismatch: {path.name}")
    rows = {}
    for line in raw.splitlines():
        record = json.loads(line)
        key = record["case_id"]
        if not isinstance(key, str) or not key or key in rows:
            raise ValueError(f"Invalid or duplicate case ID in {path.name}")
        rows[key] = record
    if list(rows) != sorted(rows):
        raise ValueError(f"Case IDs must be sorted in {path.name}")
    return rows


def verify_span(record, snapshots, cache, *, quote_required=False):
    """Verify exact Unicode offsets against the local, hash-addressed source text."""
    identifiers = tuple(record[field] for field in IDENTITY)
    if not all(isinstance(field, str) and field for field in identifiers):
        raise ValueError("Source identity fields cannot be empty")
    archive, source_hash = identifiers[2:4]
    if not HASH.fullmatch(archive) or not HASH.fullmatch(source_hash):
        raise ValueError("Invalid source digest")
    if source_hash not in cache:
        raw = (snapshots / f"{source_hash}.txt").read_bytes()
        if digest(raw) != source_hash:
            raise ValueError("Extracted source snapshot hash mismatch")
        cache[source_hash] = raw.decode("utf-8")
    source = cache[source_hash]
    start, end = record["start_offset"], record["end_offset"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source):
        raise ValueError("Evidence offsets outside source snapshot")
    if (quote_required or "quote" in record) and source[start:end] != record.get("quote"):
        raise ValueError("Evidence quotation does not match source offsets")
    return identifiers, start, end


def rate(hits, count):
    if not count:
        return {"hits": hits, "total": 0, "rate": None, "wilson95": None}
    p, z = hits / count, 1.95996398454
    divisor = 1 + z*z/count
    center = (p + z*z/(2*count)) / divisor
    radius = z * sqrt(p*(1-p)/count + z*z/(4*count*count)) / divisor
    return {"hits": hits, "total": count, "rate": p,
            "wilson95": [max(0, center-radius), min(1, center+radius)]}


def summarize(cases):
    columns = (*STANCES, "failed")
    confusion = {label: dict.fromkeys(columns, 0) for label in STANCES}
    eligible = [row for row in cases if row["evidence_eligible"]]
    for row in cases:
        confusion[row["gold"]][row["prediction"]] += 1
    first = rate(sum(row["first"] for row in eligible), len(eligible))
    any_match = rate(sum(row["any"] for row in eligible), len(eligible))
    f1 = {}
    for label in STANCES[:2]:
        true = confusion[label][label]
        actual = sum(confusion[label].values())
        predicted = sum(confusion[gold][label] for gold in STANCES)
        f1[label] = (2*true/(actual+predicted)) if actual else None
    macro_f1 = sum(f1.values()) / 2 if None not in f1.values() else None
    return {
        "cases": len(cases), "first": first, "any": any_match, "confusion": confusion, "f1": f1,
        "contradiction_macro_f1": macro_f1,
        "false_contradictions": confusion["support"]["contradiction"] + confusion["insufficient"]["contradiction"],
        "abstentions": sum(confusion[label]["insufficient"] for label in STANCES),
        "failures": sum(confusion[label]["failed"] for label in STANCES),
        "status_counts": dict(Counter(row["status"] for row in cases)),
        "first_misses": len(eligible) - first["hits"],
        "any_misses": len(eligible) - any_match["hits"],
        "source_failures": sum(row.get("collection_status") == "unavailable" for row in cases),
        "partial_collection": sum(row.get("collection_status") == "partial" for row in cases),
        "unverified_finding_slots": sum(row.get("unverified_finding_slots", 0) for row in cases),
        "thresholds_met": bool(eligible and first["rate"] >= .85 and any_match["rate"] >= .90
                               and macro_f1 is not None and macro_f1 >= .85),
    }


def score(root, snapshots, expected_freeze):
    freeze_raw = (root / "freeze.json").read_bytes()
    if digest(freeze_raw) != expected_freeze:
        raise ValueError("Freeze hash does not match the curator-provided digest")
    frozen = json.loads(freeze_raw)
    run = json.loads((root / "run.json").read_bytes())
    if run["freeze_sha256"] != expected_freeze:
        raise ValueError("Run does not reference the curator freeze")
    if not timestamp(frozen["frozen_at"]) < timestamp(run["started_at"]) < timestamp(run["cutoff_at"]):
        raise ValueError("Freeze, run start and cutoff are out of order")
    cutoff = timestamp(run["cutoff_at"])
    first_time = timestamp(run["started_at"])
    k = frozen["top_k"]
    if type(k) is not int or not 1 <= k <= 50:
        raise ValueError("Frozen top-k is out of bounds")
    inputs = locked_rows(root / "inputs.jsonl", frozen["inputs_sha256"])
    gold = locked_rows(root / "gold.jsonl", frozen["gold_sha256"])
    outputs = locked_rows(root / "outputs.jsonl", run["outputs_sha256"])
    if not inputs or inputs.keys() != gold.keys() or not outputs.keys() <= inputs.keys():
        raise ValueError("Input, gold and output case IDs do not agree")
    cache, cases = {}, []
    for case_id, case in inputs.items():
        domain, mode, label = case["domain"], case["run_mode"], gold[case_id]["stance"]
        if domain not in DOMAINS or mode not in MODES or label not in STANCES:
            raise ValueError(f"Unknown domain, run mode, or stance: {case_id}")
        targets = [verify_span(span, snapshots, cache) for span in gold[case_id]["spans"]]
        if label != "insufficient" and not targets:
            raise ValueError(f"Directional gold needs a source span: {case_id}")
        output = outputs.get(case_id)
        status, prediction, matches = "missing", "failed", []
        if output is not None:
            status = output["status"]
            if status == "completed":
                completed = timestamp(output["completed_at"])
                if completed < first_time:
                    raise ValueError(f"Output was recorded before the run: {case_id}")
                if completed > cutoff:
                    status = "late"
                else:
                    stance_status = output.get("stance_status", "predicted")
                    if stance_status == "failed" and output.get("stance") is None:
                        prediction, status = "failed", "stance_failed"
                    else:
                        prediction = output["stance"]
                        if stance_status != "predicted" or prediction not in STANCES:
                            raise ValueError(f"Unknown output stance: {case_id}")
                    spans = output["findings"]
                    if not isinstance(spans, list):
                        raise ValueError(f"Findings must be an ordered list: {case_id}")
                    gap = output.get("evidence_gap")
                    explicit_abstention = prediction == "insufficient" and isinstance(gap, str) and gap.strip()
                    # Unverified slots retain rank, but cannot qualify a prediction.
                    # A documented evidence gap is distinct from an unavailable source.
                    if not any(span is not None for span in spans[:k]):
                        if output.get("collection_status") == "unavailable":
                            status, prediction = "source_unavailable", "failed"
                        elif spans or not explicit_abstention:
                            status, prediction = "empty", "failed"
                    for span in spans[:k]:
                        if span is None:
                            if output.get("prediction_policy") != "unanimous-explicit-screen-v1":
                                raise ValueError(f"Unverified slot without an export policy: {case_id}")
                            matches.append(False)
                            continue
                        sid, start, end = verify_span(span, snapshots, cache, quote_required=True)
                        matches.append(any(sid == tid and start <= left < right <= end
                                           for tid, left, right in targets))
            elif status not in {"failed", "timeout", "cancelled"}:
                raise ValueError(f"Unknown output status: {case_id}")
        cases.append({"case_id": case_id, "domain": domain, "mode": mode, "gold": label,
                      "status": status, "prediction": prediction, "evidence_eligible": bool(targets),
                      "collection_status": (output or {}).get("collection_status"),
                      "unverified_finding_slots": sum(span is None for span in (output or {}).get("findings", [])),
                      "first": bool(matches and matches[0]), "any": any(matches)})
    by_domain = {}
    for domain in DOMAINS:
        selected = [row for row in cases if row["domain"] == domain]
        by_domain[domain] = summarize(selected)
        by_domain[domain]["by_mode"] = {mode: summarize([row for row in selected if row["mode"] == mode])
                                        for mode in MODES}
    return {"freeze_sha256": expected_freeze, "outputs_sha256": run["outputs_sha256"],
            "run_id": run["run_id"], "top_k": k, "domains": by_domain, "cases": cases,
            "numeric_thresholds_met_in_every_domain": all(report["thresholds_met"] for report in by_domain.values()),
            "independent_signoff_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("--snapshots", required=True, type=Path)
    parser.add_argument("--freeze-sha256", required=True, help="Curator's independently recorded freeze hash")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = score(args.run_directory, args.snapshots, args.freeze_sha256)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
