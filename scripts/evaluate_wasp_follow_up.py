"""Development-only metadata probe. Does not score scientific correctness."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import urllib.parse
import urllib.request

from ares.collection import draft_counterevidence, question_keywords
from ares.providers import ENDPOINT

QUESTION = "Did JWST detect carbon dioxide in the atmosphere of WASP-39b?"
TARGET_IN_TITLE = re.compile(r"\bWASP[\s‐‑‒–—-]+39\s*b\b", re.I)


def baseline(question):
    terms = " AND ".join(f'"{word}"' for word in question_keywords(question))
    return terms + ' AND (replication OR disagreement OR "non-detection" OR comparison)'


def measure(query, output, tag):
    params = urllib.parse.urlencode({"query": query, "format": "json", "pageSize": 8, "resultType": "lite"})
    request = urllib.request.Request(ENDPOINT + "?" + params, headers={"User-Agent": "ARES/0.5"})
    with urllib.request.urlopen(request, timeout=25) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Provider response exceeded the current size budget")
    snapshot = json.loads(raw)
    records = snapshot["resultList"]["result"]
    (output / (tag + ".json")).write_bytes(raw)
    title_matches = [row for row in records if TARGET_IN_TITLE.search(row.get("title") or "")]
    return {"query": query, "returned": len(records), "title_matches": len(title_matches),
            "matching_dois": [row.get("doi") for row in title_matches],
            "snapshot_sha256": hashlib.sha256(raw).hexdigest()}


def main(output):
    output.mkdir(parents=True, exist_ok=True)
    question = QUESTION
    probes = {"baseline": baseline(question), "anchored": draft_counterevidence(question)[1]}
    report = {"question": question, "time": datetime.now(timezone.utc).isoformat()}
    for label, query in probes.items():
        try:
            report[label] = measure(query, output, label)
        except (OSError, ValueError, KeyError) as exc:
            report[label] = {"status": "provider unavailable or invalid response", "type": type(exc).__name__}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    main(args.output)
