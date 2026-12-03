"""Verify real public sources, retrying transient transport failures once."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
import time

from ares.providers import EuropePMC, ProviderError

ARTICLES = ("PMC4383902", "PMC5753258")
QUERY = '"humidity" AND "coating" AND "stability"'
TRANSIENT = {"timeout", "network_error", "rate_limited", "upstream_unavailable"}
MAX_WAIT = 30


def bounded_delay(attempts):
    if not attempts or any(attempt["reason"] not in TRANSIENT for attempt in attempts):
        return None
    pause = max(15, *(attempt.get("retry_after_seconds", 0) for attempt in attempts))
    return pause if pause <= MAX_WAIT else None


def check_article(provider, pmcid, *, sleep=time.sleep):
    retries = []
    for attempt in range(2):
        try:
            document = provider.fulltext(pmcid)
            metadata = document["document"]
            raw = base64.b64decode(metadata.get("original_xml_base64")
                                   or metadata["original_content_base64"], validate=True)
            assert hashlib.sha256(raw).hexdigest() == metadata["original_sha256"]
            size = len(document["text"])
            assert size > 1000 and metadata["locations"]
            assert all(0 <= loc["start"] < loc["end"] <= size for loc in metadata["locations"])
            assert metadata["identity_status"] in {"matched", "not_reported"}
            return {"pmcid": pmcid, "status": "passed", "provider": document["origin"],
                    "license": document["license_status"], "identity_status": metadata["identity_status"],
                    "characters": size, "locations": len(metadata["locations"]),
                    "original_sha256": metadata["original_sha256"], "retries": retries}
        except ProviderError as exc:
            delay = bounded_delay(exc.attempts) if not attempt else None
            if delay is not None:
                retries.append({"delay_seconds": delay, "attempts": exc.attempts})
                sleep(delay)
                continue
            return {"pmcid": pmcid, "status": "failed", "error_type": type(exc).__name__,
                    "attempts": exc.attempts, "retries": retries}
        except Exception as exc:
            # Bad identity, malformed data, and provenance mismatches are never retried.
            return {"pmcid": pmcid, "status": "failed", "error_type": type(exc).__name__, "retries": retries}


def main():
    provider = EuropePMC()
    results = []
    try:
        titles = provider.search_titles(QUERY)
        assert titles and all(item["origin"] in {"europepmc_metadata", "ncbi_summary_metadata"}
                              and item["title"] for item in titles)
        results.append({"scope": "prior-art title search", "status": "passed", "titles": len(titles),
                        "providers": sorted({item["origin"] for item in titles}), "query": QUERY})
    except Exception as exc:
        results.append({"scope": "prior-art title search", "status": "failed",
                        "error": str(exc), "cause": str(exc.__cause__)[:200]})
    paused = False
    for pmcid in ARTICLES:
        if paused:
            results.append({"pmcid": pmcid, "status": "failed", "reason": "provider_cooldown"})
            continue
        result = check_article(provider, pmcid)
        results.append(result)
        paused = result["status"] == "failed" and any(
            attempt["reason"] == "rate_limited" for attempt in result.get("attempts", [])
        )
    record = {"checked_at": datetime.now(timezone.utc).isoformat(), "checks": results,
              "passed": all(item["status"] == "passed" for item in results)}
    output = json.dumps(record, indent=2)
    print(output)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as stream:
            fence = chr(96) * 3
            stream.write(f"## Live full-text contract\n{fence}json\n{output}\n{fence}\n")
    if not record["passed"]:
        raise SystemExit("Live full-text verification failed; do not mark complete")


if __name__ == "__main__":
    main()
