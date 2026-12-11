"""Opt-in same-snapshot recovery that cannot displace primary findings."""

import hashlib
import math
from pathlib import Path

from . import retrieval, semantic_evidence_ranker as incumbent
from .source_trace import ARCHIVES, NONPRIMARY, load_trace

POLICY = "integrated-protected-v2"
SPARSE_BELOW = 6
EXTRA_LIMIT = 2
LEXICAL_LIMIT = 16
DENSE_PROBE = 5


def load_model():
    _, digest = incumbent.load_model()
    return None, hashlib.sha256(Path(__file__).read_bytes() + bytes.fromhex(digest)).hexdigest()


def _checked_scores(question, texts):
    scores = [float(v) for v in retrieval.DENSE.rerank(question, texts)]
    if len(scores) != len(texts) or not all(map(math.isfinite, scores)):
        raise ValueError("Invalid local evidence reranker scores")
    return scores


def nonoverlapping(candidate, selected):
    left, right = candidate["start_offset"], candidate["end_offset"]
    return right > left and all(
        candidate["source_id"] != row["source_id"] or
        4 * max(0, min(right, row["end_offset"]) - max(left, row["start_offset"]))
        < min(right - left, row["end_offset"] - row["start_offset"])
        for row in selected
    )


def supplement(storage, db, project_id, question, baseline, details, dense, limit,
               *, exclude_digest=None, exclude_draft_inputs=False):
    audit = {"policy": POLICY, "added": 0, "dense_only": 0, "lexical_only": 0, "both": 0}
    if (not baseline or details.get("mode") != "hybrid" or not details.get("reranked")
            or len(baseline) >= min(limit, SPARSE_BELOW)):
        return baseline, dict(audit, outcome="no_sparse_hybrid_baseline")
    anchor = baseline[0]
    source_id, origin = anchor["source_id"], anchor["origin"]
    if (origin not in ARCHIVES | {"user_supplied"}
            or any(p["source_id"] != source_id or p["digest"] != anchor["digest"] for p in baseline)
            or (exclude_digest and anchor["digest"] == exclude_digest)
            or load_trace(db, source_id, origin, anchor.get("license_status"), {})["status"] in NONPRIMARY):
        return baseline, dict(audit, outcome="excluded_snapshot")
    rows, routes = {}, {}
    known = {p["id"] for p in baseline}

    def offer(row, route):
        key = row["id"]
        if key not in known:
            rows.setdefault(key, row)
            routes.setdefault(key, set()).add(route)

    metadata = {field: anchor[field] for field in
                ("url", "digest", "license_status", "retrieved_at", "title", "study_id", "origin", "review_version")}
    # Coordinates came from the same scoped retrieval call, not from arbitrary URL text.
    for sid, left, right in dense[:DENSE_PROBE]:
        if sid == source_id:
            row = db.execute("SELECT * FROM passages WHERE project_id=? AND source_id=? "
                             "AND start_offset=? AND end_offset=?", (project_id, sid, left, right)).fetchone()
            if row is not None:
                offer(dict(row, **metadata), "dense")

    lexical = storage.search(db, project_id, question, limit=LEXICAL_LIMIT, per_snapshot=LEXICAL_LIMIT,
                             exclude_digest=exclude_digest, exclude_draft_inputs=exclude_draft_inputs)
    for row in lexical:
        if row["source_id"] == source_id and row["digest"] == anchor["digest"] and row["origin"] == origin:
            offer(row, "lexical")

    expanded = {}
    for row in rows.values():
        for window in retrieval.expand_passages(db, [row]):
            if nonoverlapping(window, baseline):
                key = (window["start_offset"], window["end_offset"])
                stored = expanded.setdefault(key, (window, set()))
                stored[1].update(routes[row["id"]])
    pool = list(expanded.values())
    if not pool:
        return baseline, dict(audit, outcome="no_distinct_window")
    try:
        scores = _checked_scores(question, [p["text"] for p, _ in pool])
    except (ImportError, OSError, ValueError, RuntimeError, TypeError, OverflowError):
        return baseline, dict(audit, outcome="reranker_unavailable")

    extra = []
    for score, (window, routes) in sorted(zip(scores, pool, strict=True), key=lambda row: -row[0]):
        if len(extra) >= min(EXTRA_LIMIT, limit - len(baseline)):
            break
        if not nonoverlapping(window, extra):
            continue
        audit["both" if len(routes) == 2 else next(iter(routes)) + "_only"] += 1
        extra.append(dict(window, coverage_origin=POLICY, rerank_score=score, recovery_routes=sorted(routes)))
    return baseline + extra, dict(audit, added=len(extra), outcome="supplemented")


def wrapped_hybrid_search(original):
    def search(storage, db, project_id, question, limit=8, *, diversify=False, **kwargs):
        dense = ()
        downstream = kwargs.pop("trace", None)

        def observe(stage, coordinates):
            nonlocal dense
            if stage == "dense_before_threshold":
                dense = coordinates[:DENSE_PROBE]
            if downstream is not None:
                downstream(stage, coordinates)

        base, metadata = original(storage, db, project_id, question, limit, diversify=diversify,
                                  trace=observe, **kwargs)
        if not diversify:
            return base, metadata
        combined, audit = supplement(
            storage, db, project_id, question, base, metadata, dense, limit,
            exclude_digest=kwargs.get("exclude_digest"), exclude_draft_inputs=kwargs.get("exclude_draft_inputs", False))
        return combined, dict(metadata, protected_recovery=audit)
    return search


def supplemental(citations):
    return [c for c in citations if c.get("coverage_origin") == POLICY]


def extract(citations, question):
    """Reproduce the incumbent over its original pool, without any replacement."""
    original = [c for c in citations if c.get("coverage_origin") != POLICY]
    return [dict(item, method=POLICY) for item in incumbent.extract(original, question)]


def follow_up(citations, question, primary_findings):
    """Offer at most one original-source sentence separately for human review."""
    candidates = supplemental(citations)
    if not candidates:
        return None
    try:
        _, ordered = incumbent._rank(candidates, question)
    except (ImportError, OSError, ValueError, RuntimeError, TypeError, OverflowError):
        return None
    existing = {(row["source_id"], row["statement"]) for row in primary_findings}
    fields = ("citation", "source_id", "start_offset", "end_offset", "statement")
    for row, _, _ in ordered:
        # Expanded windows may overlap slightly while still covering new text.
        # Do not show the same sentence a second time just because its label changed.
        if (row["source_id"], row["statement"]) not in existing:
            return {key: row[key] for key in fields}
    return None
