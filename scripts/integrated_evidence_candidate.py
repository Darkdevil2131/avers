"""Evaluate coordinated same-snapshot retrieval and guarded sentence selection.

The experiment uses only exact source spans; neither reranking nor a match
creates a scientific verdict. Kept outside the application's settings.
"""

import hashlib
import math
from pathlib import Path

from ares import retrieval, semantic_evidence_ranker as incumbent
from ares.agents import select_findings
from ares.source_trace import ARCHIVES, NONPRIMARY, load_trace
from scripts.lexical_coverage_candidate import nonoverlapping

POLICY = "integrated-evidence-v1"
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
        return combined, dict(metadata, coverage_experiment=audit)
    return search


def _identity(row):
    return row["source_id"], row["start_offset"], row["end_offset"]


def extract(citations, question):
    """Keep the first two incumbent findings. One alternate must win twice.

    Standalone and evidence-focused context must both prefer the alternate
    over the third finding. These are relevance votes, not corroboration.
    """
    originals = [c for c in citations if c.get("coverage_origin") != POLICY]
    baseline = incumbent.extract(originals, question)
    selected = [dict(f, method=POLICY) for f in baseline]
    if not baseline:
        # With genuinely eligible recovery only, do not discard exact evidence.
        return [dict(f, method=POLICY) for f in incumbent.extract(citations, question)]
    primary, rows = incumbent.eligible_candidates(citations, question)
    if not rows:
        return selected
    by_label = {c["label"]: c for c in primary}
    base_keys = {_identity(f) for f in baseline}
    contexts = {_identity(f): incumbent._context(by_label[f["citation"]], f) for f in [*rows, *baseline]}
    last = baseline[-1]
    used_contexts = {contexts[_identity(f)][0] for f in baseline}
    same_study = {c.get("digest") for c in primary}
    # Avoid trading evidence between distinct studies. Study diversity retains
    # its original behavior; specialist-owned results are still postprocessed.
    if len(same_study) != 1:
        return selected
    challengers = [f for f in rows if _identity(f) not in base_keys
                   and contexts[_identity(f)][0] not in used_contexts]
    if not challengers:
        return selected
    contenders = [last, *challengers]
    sentences = [f["statement"] for f in contenders]
    joint = ["Evidence sentence: " + f["statement"][:1200] + "\nContext: " + contexts[_identity(f)][1]
             for f in contenders]
    inputs = list(dict.fromkeys(sentences + joint))
    try:
        scores = dict(zip(inputs, _checked_scores(question, inputs), strict=True))
    except (ImportError, OSError, ValueError, RuntimeError, TypeError, OverflowError):
        return selected
    eligible = [(f, .65 * scores[s] + .35 * scores[j])
                for f, s, j in zip(challengers, sentences[1:], joint[1:], strict=True)
                if scores[s] > scores[sentences[0]] and scores[j] > scores[joint[0]]]
    if eligible:
        finding, score = max(eligible, key=lambda item: item[1])
        new = select_findings([dict(finding, method=POLICY, selection_score=score)], primary, diversify=False)
        return selected[:2] + new
    return selected
