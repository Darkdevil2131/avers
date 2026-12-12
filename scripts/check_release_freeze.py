"""Validate a curator's held-out scientific cohort before an ARES run, offline."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import unquote, urlsplit

try:
    from .score_release_evaluation import DOMAINS, HASH, MODES, STANCES, digest, locked_rows, timestamp, verify_span
except ImportError:  # direct command-line invocation
    from score_release_evaluation import DOMAINS, HASH, MODES, STANCES, digest, locked_rows, timestamp, verify_span


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identifier(value):
    require(isinstance(value, str) and bool(value.strip()) and value == value.strip(), "Invalid identifier")
    return value.casefold()


_PMC_LOCATOR = re.compile(
    r"https?://(?:(?:www\.)?europepmc\.org/(?:articles/|article/PMC/)"
    r"|pmc\.ncbi\.nlm\.nih\.gov/articles/|www\.ncbi\.nlm\.nih\.gov/pmc/articles/)"
    r"(pmc[0-9]{1,12})/?(?:[?#].*)?", re.I,
)
_DOI_LOCATOR = re.compile(r"https?://(?:dx\.)?doi\.org/(10\.[0-9]{4,9}/[^\s?#]+)(?:[?#].*)?", re.I)


def publication_locator(value):
    """Use only literal article resolver URLs from the locked manifest."""
    if not isinstance(value, str) or value != value.strip() or len(value) > 2048:
        return None
    lowered = unquote(value).casefold()
    match = _PMC_LOCATOR.fullmatch(lowered) or _DOI_LOCATOR.fullmatch(lowered)
    return match[1] if match else None


def study_key(value):
    value = identifier(value)
    locator = publication_locator(value)
    if locator:
        return locator
    if value.startswith("doi:"):
        return identifier(value[4:].strip())
    return value


WORKER_FIELDS = {"case_id", "claim", "question", "domain", "run_mode", "allowed_context",
                 "fingerprint", "corpus_sha256"}
FINGERPRINT_FIELDS = {"subject", "variable", "units", "population_or_material", "conditions",
                      "study_design", "outcome", "measurement", "timeframe"}
PUBLICATION_ID = re.compile(r"(?<!\d)10\.\d{4,9}/\S+|\bpmc\s*\d+\b|\bpmid\s*:?\s*\d+\b")


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", unquote(value)).casefold().split())


def worker_input_errors(case, spans):
    """Check the complete input envelope, even for discovery cases with no gold spans."""
    fields = case.keys() - {"fingerprint"}
    fingerprint = case.get("fingerprint", {})
    if (not fields <= WORKER_FIELDS or not isinstance(fingerprint, dict)
            or not fingerprint.keys() <= FINGERPRINT_FIELDS
            or any(not isinstance(case[k], str) for k in fields)
            or any(not isinstance(value, str) for value in fingerprint.values())):
        yield "unexpected_worker_input"
        return
    if case["run_mode"] != "discovery":
        return
    values = [normalized(case[k]) for k in fields] + [normalized(v) for v in fingerprint.values()]
    studies = {normalized(study_key(span["canonical_study_id"])) for span in spans}
    identifiers = {study for study in studies if study.startswith(("10.", "pmc"))}
    identifiers.update(normalized(span["source_url"]) for span in spans)
    if (any(PUBLICATION_ID.search(value) for value in values)
            or any(key in value for key in identifiers for value in values)):
        yield "discovery_contains_gold_identifier"
    # Catch copied passages without rejecting ordinary shared terms or a numeric cell.
    # Short quotations, paraphrases and indirect hints still need curator inspection.
    for span in spans:
        quote = normalized(span["quote"])
        if len(quote.split()) >= 4 and any(quote in value for value in values):
            yield "discovery_contains_gold_quote"
            break


def evidence_keys(span):
    """Identity across DOI spelling, exact snapshots and curator-declared clusters."""
    keys = {
        ("study", study_key(span["canonical_study_id"])),
        ("observation", identifier(span["observation_cluster_id"])),
        ("archive", span["source_archive_sha256"]),
        ("text", span["extracted_text_sha256"]),
    }
    location_key = publication_locator(span.get("source_url"))
    if location_key:
        keys.add(("study", location_key))
    return keys


def read_json(path, checksum):
    raw = path.read_bytes()
    require(digest(raw) == checksum, f"Manifest hash mismatch: {path.name}")
    return json.loads(raw)


def index_development(rows):
    require(bool(rows), "A development overlap registry is required")
    registry = set()
    for row in rows.values():
        for field in ("source_archive_sha256", "extracted_text_sha256"):
            require(bool(HASH.fullmatch(row[field])), f"Bad development hash: {field}")
        registry.update(evidence_keys(row))
    return registry


def verify_archive(span, archives, checked):
    """Require already-authorized archive bytes named by their expected SHA-256."""
    checksum = span["source_archive_sha256"]
    if checksum in checked:
        return
    path = archives / f"{checksum}.archive"
    digestor = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digestor.update(chunk)
    require(digestor.hexdigest() == checksum, "Source archive snapshot hash mismatch")
    checked.add(checksum)


def lineage_count(cases):
    """Count connected evidence units; renamed copies don't add a unit."""
    parents = list(range(len(cases)))

    def find(i):
        while i != parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    seen = {}
    for i, keys in enumerate(cases):
        for key in keys:
            if key in seen:
                parents[find(i)] = find(seen[key])
            else:
                seen[key] = i
    return len({find(i) for i in range(len(cases))})


def examine(root, snapshots, archives, expected_freeze):
    frozen = read_json(root / "freeze.json", expected_freeze)
    timestamp(frozen["frozen_at"])
    top_k = frozen["top_k"]
    require(type(top_k) is int and 1 <= top_k <= 50, "Frozen top-k is out of bounds")
    minimum = frozen["minimum_cases_per_domain_and_stance"]
    require(type(minimum) is int and minimum > 0, "Record positive per-domain, per-stance minimum before freeze")
    inputs = locked_rows(root / "inputs.jsonl", frozen["inputs_sha256"])
    gold = locked_rows(root / "gold.jsonl", frozen["gold_sha256"])
    registry = locked_rows(root / "development.jsonl", frozen["development_sha256"])
    reviewers = read_json(root / "reviewers.json", frozen["reviewers_sha256"])
    require(bool(inputs) and inputs.keys() == gold.keys(), "Input and gold case IDs do not agree")
    forbidden = index_development(registry)
    counts, by_mode, failures, clusters = Counter(), Counter(), [], {}
    stratum_clusters, adjudications = {}, set()
    cache, checked_archives = {}, set()
    for case_id, case in inputs.items():
        annotation = gold[case_id]
        domain, mode, stance = case["domain"], case["run_mode"], annotation["stance"]
        require(domain in DOMAINS and mode in MODES and stance in STANCES, f"Invalid stratum: {case_id}")
        counts[domain, stance] += 1
        by_mode[domain, mode] += 1
        if not isinstance(case.get("claim"), str) or not case["claim"].strip():
            failures.append({"case_id": case_id, "reason": "empty_claim"})
        if mode == "discovery" and (case.get("corpus_sha256") or case.get("target_study_ids")):
            failures.append({"case_id": case_id, "reason": "discovery_input_contains_target_or_corpus"})
        if mode == "provided_corpus" and not HASH.fullmatch(str(case.get("corpus_sha256", ""))):
            failures.append({"case_id": case_id, "reason": "missing_provided_corpus_digest"})
        review_ids = annotation["reviewer_ids"]
        adjudication = identifier(annotation["adjudication_id"])
        if adjudication in adjudications:
            failures.append({"case_id": case_id, "reason": "reused_adjudication_record"})
        adjudications.add(adjudication)
        adjudicator = annotation["adjudicator_id"]
        if (not isinstance(review_ids, list) or len(review_ids) != 2
                or len({identifier(x) for x in [*review_ids, adjudicator]}) != 3
                or any(domain not in reviewers.get(r, {}).get("domains", [])
                       or not reviewers.get(r, {}).get("qualification")
                       for r in [*review_ids, adjudicator])
                or set(annotation.get("independent_stances", {})) != set(review_ids)
                or any(label not in STANCES for label in annotation["independent_stances"].values())):
            failures.append({"case_id": case_id, "reason": "missing_distinct_qualified_reviewer_declarations"})
        spans = annotation["spans"]
        if stance == "insufficient" and not str(annotation.get("evidence_gap") or "").strip():
            failures.append({"case_id": case_id, "reason": "insufficient_gold_needs_evidence_gap"})
        if stance != "insufficient" and not spans:
            failures.append({"case_id": case_id, "reason": "missing_directional_gold_span"})
        cluster = identifier(annotation["observation_cluster_id"])
        current = {("observation", cluster)}
        for span in spans:
            verify_span(span, snapshots, cache, quote_required=True)
            verify_archive(span, archives, checked_archives)
            url = urlsplit(span["source_url"])
            require(url.scheme == "https" and url.hostname and not url.username and not url.password,
                    f"Source URL must be a public HTTPS locator: {case_id}")
            require(bool(str(span["passage_locator"]).strip()), f"Missing passage locator: {case_id}")
            if span["reuse_status"] != "open_reuse":
                failures.append({"case_id": case_id, "reason": "snapshot_has_no_open_reuse_declaration"})
            current.update(evidence_keys(span))
        for reason in worker_input_errors(case, spans):
            failures.append({"case_id": case_id, "reason": reason})
        leaked = sorted({kind for kind, _ in current & forbidden})
        if leaked:
            failures.append({"case_id": case_id, "reason": "development_overlap", "matched_on": leaked})
        stratum_clusters.setdefault((domain, stance), []).append(current)
        clusters.setdefault(domain, []).append(current)
    for domain in DOMAINS:
        for stance in STANCES:
            unique = lineage_count(stratum_clusters.get((domain, stance), ()))
            if unique < minimum:
                failures.append({"domain": domain, "stance": stance, "reason": "below_frozen_cluster_minimum",
                                 "unique_clusters": unique, "minimum": minimum})
    return {
        "freeze_sha256": expected_freeze,
        "structural_preflight_passed": not failures,
        "domain_stance_counts": {d: {s: counts[d, s] for s in STANCES} for d in DOMAINS},
        "domain_mode_counts": {d: {m: by_mode[d, m] for m in MODES} for d in DOMAINS},
        "unique_evidence_lineages": {d: lineage_count(clusters.get(d, ())) for d in DOMAINS},
        "verified_archive_byte_counts": len(checked_archives),
        "failures": failures,
        "independent_signoff_verified": False,
        "scientific_accuracy_verified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("freeze_directory", type=Path)
    parser.add_argument("--snapshots", required=True, type=Path)
    parser.add_argument("--archives", required=True, type=Path)
    parser.add_argument("--freeze-sha256", required=True)
    args = parser.parse_args()
    try:
        result = examine(args.freeze_directory, args.snapshots, args.archives, args.freeze_sha256)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f"Cohort preflight failed: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0 if result["structural_preflight_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
