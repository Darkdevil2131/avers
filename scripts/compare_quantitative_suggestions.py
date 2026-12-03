"""Compare the opt-in policy on licensed development abstracts; not a release benchmark."""
import hashlib
import json
from urllib.request import urlopen

from ares.documents import parse_bioc
from ares.draft_review import draft_excerpts, suggest_claims
from ares.text_spans import sentence_spans

# The first two annotations come from compare_draft_suggestions.py.
# The third targets concrete atmospheric results in the known CO2 paper,
# counting the measured band, model fit and tentative feature as candidates.
CASES = {
    "PMC11550449": (10, {6, 9, 10}),
    "PMC12501172": (10, {5}),
    "PMC9946830": (9, {5, 6, 7, 9}),
}


def evaluate():
    for identifier, (count, labels) in CASES.items():
        url = f"https://www.ncbi.nlm.nih.gov/research/bionlp/RESTful/pmcoa.cgi/BioC_json/{identifier}/unicode"
        with urlopen(url, timeout=20) as response:
            raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("BioC response exceeds the development check limit.")
        source = parse_bioc(raw, identifier)
        abstract = next(p["text"] for p in json.loads(raw)[0]["documents"][0]["passages"]
                        if p["infons"].get("section_type") == "ABSTRACT")
        sentences = [abstract[a:b] for a, b in sentence_spans(abstract)]
        if len(sentences) != count:
            raise ValueError(f"{identifier}: sentence count changed; re-review development labels.")
        expected = {sentences[index - 1] for index in labels}
        offered, truncated = draft_excerpts(abstract, [
            {"page": 1, "start": 0, "end": len(abstract), "method": "text_layer"},
        ])
        if truncated:
            raise ValueError(f"{identifier}: eligible-passage list was capped.")
        available = {c["quote"] for c in offered}
        result = {"case": identifier, "license": source["license_status"],
                  "abstract_sha256": hashlib.sha256(abstract.encode()).hexdigest(),
                  "annotated": len(expected), "not_offered": len(expected - available)}
        for opt_in in (False, True):
            found = {c["quote"] for c in suggest_claims(offered, quantitative=opt_in) if c["suggested_claim"]}
            result["experimental" if opt_in else "default"] = {
                "matched": len(found & expected), "suggested": len(found),
                "missed_after_offering": len((expected & available) - found),
            }
        print(json.dumps(result))


if __name__ == "__main__":
    evaluate()
