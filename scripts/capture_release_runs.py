"""Capture existing authenticated ARES runs without reading scientific gold."""

import argparse
import json
import math
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from ares.providers import retry_after_seconds
from ares.replay import MAX_BUNDLE_BYTES, replay_markdown
from scripts.export_release_outputs import SAFE_ID, STATUSES, require
from scripts.score_release_evaluation import HASH, digest, locked_rows, timestamp

MAX_CASES = 256
MAX_CAPTURE_BYTES = 512_000_000
MAX_ARCHIVE_BYTES = 4_000_000
MAX_EVENT_PAGES = 8
MAX_GET_ATTEMPTS = 3
MAX_RETRY_DELAY = 120
MAX_BATCH_RETRY_SLEEP = 1800
MATCHED_REPORT_FIELDS = ("run_id", "question", "citations", "findings", "claim_screen", "collection")


def loopback_origin(value):
    parsed = urlsplit(value)
    require(parsed.scheme in {"http", "https"} and parsed.hostname in {"127.0.0.1", "::1"}
            and not parsed.username and not parsed.password and parsed.path in {"", "/"}
            and not parsed.query and not parsed.fragment, "Use an explicit loopback ARES origin")
    require(parsed.port is not None, "Supply the ARES port explicitly")
    return value.rstrip("/")


def canonical_uuid(value):
    require(isinstance(value, str) and str(UUID(value)) == value, "Invalid ARES resource identifier")
    return value


class Capture:
    def __init__(self, client, directory, extractor_revision, model_pin=None):
        self.client = client
        self.directory = directory
        self.archives = directory / "archives"
        self.snapshots = directory / "snapshots"
        self.archives.mkdir()
        self.snapshots.mkdir()
        self.extractor_revision = extractor_revision
        self.model_pin = model_pin
        self.spent = 0
        self.retry_sleep = 0

    def get(self, path, limit, params=None):
        for attempt in range(1, MAX_GET_ATTEMPTS + 1):
            with self.client.stream("GET", path, params=params) as response:
                status = response.status_code
                if status == 200:
                    chunks = []
                    count = 0
                    for chunk in response.iter_bytes():
                        count += len(chunk)
                        self.spent += len(chunk)
                        require(count <= limit and self.spent <= MAX_CAPTURE_BYTES, "Capture byte budget exceeded")
                        chunks.append(chunk)
                    return b"".join(chunks)
                error = f"ARES returned HTTP {status} during capture"
                require(status in {429, 503}, error)
                delay = retry_after_seconds(response.headers)
                require(delay is not None and delay <= MAX_RETRY_DELAY,
                        f"{error} (missing, invalid, or excessive Retry-After)")
                require(attempt < MAX_GET_ATTEMPTS, f"{error} (retry limit reached)")
            # Release the response and its connection before waiting. Retry only
            # the same authenticated read; never replay a submission or a write.
            wait = max(1, math.ceil(delay))
            require(self.retry_sleep + wait <= MAX_BATCH_RETRY_SLEEP,
                    f"{error} (batch retry sleep budget exceeded)")
            self.retry_sleep += wait
            time.sleep(wait)

    def completion(self, path, run_id):
        after = 0
        markers = []
        for _ in range(MAX_EVENT_PAGES):
            rows = json.loads(self.get(path + "/events", 2_000_000, {"after": after}))
            for event in rows:
                require(event["run_id"] == run_id and event["id"] > after, "Run event identity or order mismatch")
                after = event["id"]
                if event["stage"] == "report" and event["payload"].get("status") == "completed":
                    value = event["created_at"]
                    timestamp(value)
                    markers.append(value)
            if len(rows) < 200:
                require(len(markers) == 1, "Expected exactly one completed report event")
                return markers[0]
        raise ValueError("Run event pagination limit exceeded")

    def one(self, case, assignment):
        project = canonical_uuid(assignment["project_id"])
        run_id = canonical_uuid(assignment["run_id"])
        root = f"/projects/{project}/runs/{run_id}"
        run = json.loads(self.get(root, 128_000))
        require(run["id"] == run_id and run["project_id"] == project, "Run identity mismatch")
        require(run["question"] == case.get("question", case["claim"]), "Run question differs from frozen input")
        mode = case["run_mode"]
        require(mode in {"discovery", "provided_corpus"}, "Unknown frozen run mode")
        require(bool(run["external"]) == (mode == "discovery"), "Run collection mode differs from frozen input")
        row = {"case_id": case["case_id"], "run_id": run_id, "status": run["status"]}
        if run["status"] in STATUSES:
            return row
        require(run["status"] == "completed", f"Run for {case['case_id']} is not terminal")
        row["completed_at"] = self.completion(root, run_id)
        report_raw = self.get(root + "/report", MAX_BUNDLE_BYTES)
        replay_raw = self.get(root + "/replay.json", MAX_BUNDLE_BYTES)
        report, replay = json.loads(report_raw), json.loads(replay_raw)
        replay_markdown(replay)
        stable = replay["report"]
        require(stable["run_id"] == run_id and all(stable.get(f) == report.get(f) for f in MATCHED_REPORT_FIELDS),
                "Report and replay do not match the assigned run")
        claim = stable.get("reviewed_claim") or {}
        require(claim.get("statement") == case["claim"] and claim.get("claim_id") == run.get("claim_id"),
                "Run is not linked to the frozen claim")
        require(not report.get("outdated_sources") and not report.get("review_links_changed")
                and not report.get("reclassified_sources"), "Saved report has changed source or review context")
        screen = stable.get("claim_screen")
        if screen:
            model = screen.get("model_sha256")
            require(isinstance(model, str) and bool(HASH.fullmatch(model)) and model == self.model_pin,
                    "Recorded screening model does not match the preregistered digest")
            row["screen_model_sha256"] = model
        if mode == "provided_corpus":
            corpus = assignment.get("corpus_sha256")
            require(isinstance(corpus, str) and bool(HASH.fullmatch(corpus)) and corpus == case.get("corpus_sha256"),
                    "Assigned corpus does not match the frozen digest")
            row["corpus_sha256"] = corpus
        citations = {c["source_id"]: c for c in stable["citations"]}
        for entry in report["source_manifest"]:
            original = entry.get("original") or {}
            if original.get("access") != "open_archive":
                continue
            sid = canonical_uuid(entry["source_id"])
            citation = citations.get(sid)
            snapshot = replay["sources"].get(sid)
            require(citation and snapshot and citation.get("digest") == snapshot["digest"] == entry["text_sha256"]
                    and citation["url"] == entry["url"], "Manifest source does not match the replay")
            checksum = original["sha256"]
            require(isinstance(checksum, str) and bool(HASH.fullmatch(checksum)), "Invalid original archive digest")
            archive = self.archives / f"{checksum}.archive"
            if not archive.exists():
                data = self.get(root + f"/sources/{sid}/original", MAX_ARCHIVE_BYTES)
                require(digest(data) == checksum, "Downloaded source archive failed checksum verification")
                archive.write_bytes(data)
            (self.snapshots / f'{snapshot["digest"]}.txt').write_bytes(snapshot["text"].encode("utf-8"))
        for label, data in (("report", report_raw), ("replay", replay_raw)):
            (self.directory / f'{case["case_id"]}.{label}.json').write_bytes(data)
            row[f"{label}_sha256"] = digest(data)
        row["extractor_revision"] = self.extractor_revision
        return row


def capture_runs(client, inputs, assignments, destination, *, extractor_revision, model_pin=None):
    require(bool(assignments) and len(assignments) <= MAX_CASES and assignments.keys() <= inputs.keys(),
            "Provide one to 256 assignments belonging to frozen inputs")
    require(isinstance(extractor_revision, str) and bool(extractor_revision.strip()), "Missing pinned extraction revision")
    require(model_pin is None or bool(HASH.fullmatch(model_pin)), "Invalid screening model pin")
    require(not destination.exists(), "Capture directory already exists")
    ids = set()
    for key, assignment in assignments.items():
        require(SAFE_ID.fullmatch(key) and inputs[key]["case_id"] == key, "Invalid case identifier")
        identifier = (canonical_uuid(assignment["project_id"]), canonical_uuid(assignment["run_id"]))
        require(identifier not in ids, "One run cannot represent several frozen cases")
        ids.add(identifier)
    with TemporaryDirectory(dir=destination.parent, prefix=".ares-capture-") as temp:
        staged = Path(temp) / "sealed"
        staged.mkdir(mode=0o700)
        writer = Capture(client, staged, extractor_revision, model_pin)
        rows = [writer.one(inputs[key], assignments[key]) for key in sorted(assignments)]
        ledger = b"".join(json.dumps(row, sort_keys=True).encode() + b"\n" for row in rows)
        (staged / "captures.jsonl").write_bytes(ledger)
        require(not destination.exists(), "Capture directory already exists")
        staged.rename(destination)
    return digest(ledger)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--inputs-sha256", required=True)
    parser.add_argument("--assignments", type=Path, required=True)
    parser.add_argument("--assignments-sha256", required=True)
    parser.add_argument("--extractor-revision", required=True)
    parser.add_argument("--screen-model-sha256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    token = os.environ.get("ARES_CAPTURE_BEARER", "")
    try:
        require(bool(token) and token.isascii() and not any(c.isspace() for c in token), "ARES_CAPTURE_BEARER is missing or invalid")
        inputs = locked_rows(args.inputs, args.inputs_sha256)
        assignments = locked_rows(args.assignments, args.assignments_sha256)
        with httpx.Client(base_url=loopback_origin(args.api), headers={"Authorization": f"Bearer {token}"},
                          follow_redirects=False, trust_env=False, timeout=15) as client:
            result = capture_runs(client, inputs, assignments, args.output,
                                  extractor_revision=args.extractor_revision, model_pin=args.screen_model_sha256)
    except (OSError, TypeError, ValueError, KeyError, httpx.HTTPError) as exc:
        parser.exit(2, f"Capture failed: {exc}\n")
    print(result)


if __name__ == "__main__":
    main()
