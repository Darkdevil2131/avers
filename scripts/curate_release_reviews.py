"""Prepare private blind ARES reviews and export only explicitly adjudicated gold."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit

from scripts.score_release_evaluation import DOMAINS, MODES, STANCES, digest, locked_rows, timestamp, verify_span

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
REFERENCE_FIELDS = ("canonical_study_id", "observation_cluster_id", "source_url",
                    "source_archive_sha256", "extracted_text_sha256", "extractor_revision", "reuse_status")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identity(value):
    require(isinstance(value, str) and ID.fullmatch(value), "Invalid curator record identifier")
    return value


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def read_checked(path, sha, *, jsonl=False):
    if jsonl:
        return locked_rows(path, sha)
    raw = path.read_bytes()
    require(digest(raw) == sha, f"Hash mismatch: {path.name}")
    return json.loads(raw)


def source_reference(source):
    ref = {key: source[key] for key in REFERENCE_FIELDS}
    for key in REFERENCE_FIELDS:
        require(nonempty(ref[key]), f"Missing source provenance: {key}")
    url = urlsplit(ref["source_url"])
    require(url.scheme == "https" and url.hostname and not url.username and not url.password,
            "Private packet sources need public HTTPS locators")
    require(ref["reuse_status"] == "open_reuse", "Source must be cleared for open reuse")
    for key in ("source_archive_sha256", "extracted_text_sha256"):
        require(re.fullmatch("[0-9a-f]{64}", ref[key]), "Invalid source digest")
    return ref


def verify_catalogs(ledger, snapshots, archives):
    checked = set()
    for entry in ledger["domains"].values():
        for case in entry["cases"].values():
            for ref in case["references"].values():
                for field, folder, suffix in (
                    ("source_archive_sha256", archives, "archive"),
                    ("extracted_text_sha256", snapshots, "txt"),
                ):
                    expected = ref[field]
                    key = (field, expected)
                    if key in checked:
                        continue
                    with (folder / f"{expected}.{suffix}").open("rb") as handle:
                        require(hashlib.file_digest(handle, "sha256").hexdigest() == expected,
                                f"Candidate source integrity failure: {field}")
                    checked.add(key)


def prepare(inputs, sources, roster):
    """Return the private ledger plus one separately distributable packet per reviewer slot."""
    require(inputs and inputs.keys() == sources.keys(), "Cases and reference lists must match")
    require(set(roster) == {case["domain"] for case in inputs.values()}, "A roster is required for each included domain")
    by_domain = {domain: [] for domain in roster}
    for case_id, case in inputs.items():
        identity(case_id)
        require(case["domain"] in DOMAINS and case["run_mode"] in MODES and nonempty(case["claim"]),
                "Unknown domain/mode or missing claim")
        if "allowed_context" in case:
            require(isinstance(case["allowed_context"], str), "Packet context must be plain text")
        catalog = sources[case_id]
        refs = {}
        for ref in catalog["references"]:
            ref_id = identity(ref["source_ref"])
            require(ref_id not in refs, "Duplicate reference identifier within a case")
            refs[ref_id] = source_reference(ref)
        request = {"case_id": case_id, "domain": case["domain"], "claim": case["claim"],
                   "allowed_context": case.get("allowed_context", ""), "references": refs,
                   "observation_cluster_id": identity(catalog["observation_cluster_id"])}
        by_domain[case["domain"]].append(request)
    ledger, packets, people = {"format": "ares-curator-ledger-v1", "domains": {}}, {}, {}
    for domain, cases in by_domain.items():
        members = roster[domain]
        require(set(members) == {"first", "second", "adjudicator"}, "Each domain needs two reviewers and one adjudicator")
        ids = [identity(row["person_id"]) for row in members.values()]
        require(len({key.casefold() for key in ids}) == 3, "Reviewer and adjudicator identities must be distinct")
        for row in members.values():
            person = row["person_id"]
            require(row.get("independent_of_development") is True and nonempty(row.get("qualification"))
                    and nonempty(row.get("credential_check_id")), "Curator must record independence and a credential check")
            if person not in people:
                people[person] = {"qualification": row["qualification"], "credential_check_id": row["credential_check_id"],
                                  "domains": []}
            require(people[person]["qualification"] == row["qualification"]
                    and people[person]["credential_check_id"] == row["credential_check_id"],
                    "Inconsistent qualification records")
            people[person]["domains"].append(domain)
        entry = {"cases": {}, "packets": {}, "adjudicator": members["adjudicator"]["person_id"]}
        for case in cases:
            entry["cases"][case["case_id"]] = case
        for slot in ("first", "second"):
            packet_id = secrets.token_hex(16)
            aliases = {secrets.token_hex(16): case["case_id"] for case in cases}
            packet_cases = [
                {**{field: entry["cases"][cid][field] for field in ("domain", "claim", "allowed_context", "references")},
                 "review_case_id": alias}
                for alias, cid in sorted(aliases.items())
            ]
            packet = {"format": "ares-blind-review-v1", "packet_id": packet_id, "cases": packet_cases}
            filename = f"{domain}-{slot}.json"
            entry["packets"][slot] = {"packet_sha256": digest(encoded(packet)), "packet_id": packet_id,
                                      "person_id": members[slot]["person_id"], "case_aliases": aliases}
            packets[filename] = packet
        ledger["domains"][domain] = entry
    ledger["reviewers"] = people
    return ledger, packets


def annotation(row, case, snapshots, cache):
    """Check explicit human decision fields and exact quotes; never derive a direction."""
    stance = row["stance"]
    require(stance in STANCES and nonempty(row["reason"]), "A permitted stance and rationale are required")
    spans = []
    for offered in row.get("spans", []):
        ref = case["references"].get(offered["source_ref"])
        require(ref is not None, "Review span points outside the approved article list")
        require(nonempty(offered.get("passage_locator")), "A precise source locator is required")
        span = {**ref, **{key: offered[key] for key in ("start_offset", "end_offset", "quote", "passage_locator")},
                "direction": stance}
        verify_span(span, snapshots, cache, quote_required=True)
        spans.append(span)
    require(stance == "insufficient" or spans, "Directional review requires exact evidence")
    require(stance != "insufficient" or nonempty(row.get("evidence_gap")), "An insufficient review needs an explicit gap")
    return {"stance": stance, "reason": row["reason"], "spans": spans,
            "evidence_gap": row.get("evidence_gap")}


def adjudication_packets(ledger, responses, snapshots):
    require(set(responses) == set(ledger["domains"]), "Response domains do not match the private ledger")
    output, private = {}, {}
    cache = {}
    for domain, data in ledger["domains"].items():
        require(set(responses[domain]) == {"first", "second"}, "Both independently submitted forms are required")
        decisions = {cid: {} for cid in data["cases"]}
        for slot, assignment in data["packets"].items():
            response, sha = responses[domain][slot]
            require(response["packet_id"] == assignment["packet_id"]
                    and response["packet_sha256"] == assignment["packet_sha256"]
                    and response["person_id"] == assignment["person_id"]
                    and response.get("no_ares_or_peer_outputs_seen") is True,
                    "Unmatched response or missing blinding declaration")
            submitted = timestamp(response["submitted_at"])
            aliases = assignment["case_aliases"]
            seen = set()
            for row in response["cases"]:
                alias = row["review_case_id"]
                require(alias in aliases and alias not in seen, "Unknown or duplicated reviewer case")
                seen.add(alias)
                case_id = aliases[alias]
                opinion = annotation(row, data["cases"][case_id], snapshots, cache)
                decisions[case_id][slot] = opinion
            require(seen == set(aliases), "Incomplete reviewer response")
            private.setdefault(domain, {})[slot] = {"sha256": sha, "submitted_at": submitted.isoformat()}
        packet_id = secrets.token_hex(16)
        packet_cases = []
        for cid, case in data["cases"].items():
            first, second = (decisions[cid][slot] for slot in ("first", "second"))
            packet_cases.append({"case_id": cid, "claim": case["claim"], "allowed_context": case["allowed_context"],
                                 "references": case["references"], "first_assessment": first,
                                 "second_assessment": second, "initial_agreement": first["stance"] == second["stance"]})
        packet = {"format": "ares-adjudication-v1", "packet_id": packet_id, "domain": domain, "cases": packet_cases}
        output[f"{domain}.json"] = packet
        private[domain].update(packet_sha256=digest(encoded(packet)), packet_id=packet_id, decisions=decisions,
                               adjudicator_id=data["adjudicator"])
    return {"format": "ares-adjudication-ledger-v1", "domains": private}, output


def finalize(ledger, adjudication_ledger, submissions, snapshots):
    require(set(ledger["domains"]) == set(adjudication_ledger["domains"]) == set(submissions),
            "Adjudication domains do not match private cases")
    gold, seen_ids, cache = [], set(), {}
    for domain, data in ledger["domains"].items():
        entry = adjudication_ledger["domains"][domain]
        submission, sha = submissions[domain]
        require(submission["packet_id"] == entry["packet_id"] and submission["packet_sha256"] == entry["packet_sha256"]
                and submission["person_id"] == entry["adjudicator_id"] == data["adjudicator"]
                and submission.get("no_ares_outputs_seen") is True,
                "Unmatched adjudication or missing blinding declaration")
        submitted = timestamp(submission["submitted_at"])
        require(all(submitted > timestamp(entry[slot]["submitted_at"]) for slot in ("first", "second")),
                "Adjudication must follow both independent submissions")
        seen = set()
        for resolution in submission["cases"]:
            cid = resolution["case_id"]
            require(cid in data["cases"] and cid not in seen, "Unknown or duplicated adjudication case")
            seen.add(cid)
            case = data["cases"][cid]
            award = annotation(resolution, case, snapshots, cache)
            adjudication_id = identity(resolution["adjudication_id"])
            require(adjudication_id.casefold() not in seen_ids, "Duplicate adjudication identifier")
            seen_ids.add(adjudication_id.casefold())
            reviewers = {slot: row["person_id"] for slot, row in data["packets"].items()}
            gold.append({
                **award, "case_id": cid, "observation_cluster_id": case["observation_cluster_id"],
                "reviewer_ids": [reviewers[slot] for slot in ("first", "second")],
                "independent_stances": {reviewers[k]: v["stance"] for k, v in entry["decisions"][cid].items()},
                "review_response_sha256": [entry[slot]["sha256"] for slot in ("first", "second")],
                "adjudicator_id": data["adjudicator"], "adjudication_id": adjudication_id,
                "adjudication_response_sha256": sha,
            })
        require(seen == set(data["cases"]), "Missing adjudication case")
    return sorted(gold, key=lambda record: record["case_id"])


def read_responses(index, directory, *, reviewer):
    """Only read expected filenames in the private submission directory."""
    loaded = {}
    for domain, hashes in index.items():
        require(domain in DOMAINS, "Unknown submission domain")
        if reviewer:
            require(set(hashes) == {"first", "second"}, "A digest is required for each reviewer response")
            loaded[domain] = {slot: (read_checked(directory / f"{domain}-{slot}.json", sha), sha)
                              for slot, sha in hashes.items()}
        else:
            loaded[domain] = read_checked(directory / f"{domain}.json", hashes), hashes
    return loaded


def write_output(directory, files):
    directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    hashes = {}
    for name, data in files.items():
        body = data if isinstance(data, bytes) else encoded(data)
        path = directory / name
        with path.open("xb") as handle:
            path.chmod(0o600)
            handle.write(body)
        hashes[name] = digest(body)
    print(json.dumps(hashes, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    first = commands.add_parser("prepare")
    for name in ("inputs", "sources", "roster"):
        first.add_argument(f"--{name}", type=Path, required=True)
        first.add_argument(f"--{name}-sha256", required=True)
    first.add_argument("--snapshots", type=Path, required=True)
    first.add_argument("--archives", type=Path, required=True)
    second = commands.add_parser("adjudicate")
    last = commands.add_parser("finalize")
    for command in (second, last):
        command.add_argument("--ledger", type=Path, required=True)
        command.add_argument("--ledger-sha256", required=True)
        command.add_argument("--submissions", type=Path, required=True)
        command.add_argument("--submission-index", type=Path, required=True)
        command.add_argument("--submission-index-sha256", required=True)
        command.add_argument("--snapshots", type=Path, required=True)
    last.add_argument("--adjudication-ledger", type=Path, required=True)
    last.add_argument("--adjudication-ledger-sha256", required=True)
    for command in (first, second, last):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.cmd == "prepare":
            ledger, packets = prepare(read_checked(args.inputs, args.inputs_sha256, jsonl=True),
                                      read_checked(args.sources, args.sources_sha256, jsonl=True),
                                      read_checked(args.roster, args.roster_sha256))
            verify_catalogs(ledger, args.snapshots, args.archives)
            ledger["manifest_sha256"] = {name: getattr(args, f"{name}_sha256")
                                         for name in ("inputs", "sources", "roster")}
            files = {"PRIVATE-ledger.json": ledger, **packets}
        else:
            ledger = read_checked(args.ledger, args.ledger_sha256)
            index = read_checked(args.submission_index, args.submission_index_sha256)
            submitted = read_responses(index, args.submissions, reviewer=args.cmd == "adjudicate")
            if args.cmd == "adjudicate":
                private, packets = adjudication_packets(ledger, submitted, args.snapshots)
                private["curator_ledger_sha256"] = args.ledger_sha256
                files = {"PRIVATE-adjudication-ledger.json": private, **packets}
            else:
                prior = read_checked(args.adjudication_ledger, args.adjudication_ledger_sha256)
                require(prior["curator_ledger_sha256"] == args.ledger_sha256, "Wrong curator ledger version")
                gold = finalize(ledger, prior, submitted, args.snapshots)
                files = {"gold.jsonl": b"".join(json.dumps(row, ensure_ascii=False, sort_keys=True).encode() + b"\n"
                                                   for row in gold), "reviewers.json": ledger["reviewers"]}
        write_output(args.output, files)
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
        parser.exit(2, f"Private review setup failed: {exc}\n")


if __name__ == "__main__":
    main()
