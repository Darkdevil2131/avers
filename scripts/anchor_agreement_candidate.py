"""Offline candidate: require the visible quote to reproduce its answer span."""

from itertools import batched

import numpy as np

from ares import semantic_evidence_ranker as incumbent
from ares.agents import select_findings
from scripts import answer_span_candidate as reader

POLICY = 'extractive-anchor-agreement-v1'
# The first two quotes are protected. Bound extra inference to the incumbent
# third plus at most eight of the existing, eligible context candidates.
MAX_CHALLENGERS = 8


def with_anchor(row, hit):
    return dict(row, answer_anchor={'start_offset': hit[1], 'end_offset': hit[2]})


def agreement(row, context_hit, isolated_hit):
    """Only the same positive original token span counts in both contexts."""
    if context_hit is None or isolated_hit is None:
        return None
    c, a, b = context_hit
    s, left, right = isolated_hit
    if c <= 0 or s <= 0 or (a, b) != (left, right):
        return None
    if reader.anchor_is_reference(with_anchor(row, context_hit)):
        return None
    return min(c, s)


def isolated_anchors(question, rows):
    tokenizer, model = reader.open_reader()
    out = {}
    for batch in batched(rows, 4):
        enc = tokenizer.encode_batch([(question, f['statement']) for f in batch])
        if any(e.ids[0] != tokenizer.token_to_id('<s>') or len(e.ids) > reader.MAX_TOKENS for e in enc):
            raise ValueError('Unexpected tokens for pinned answer reader')
        arrays = {'input_ids': np.asarray([e.ids for e in enc], dtype=np.int64),
                  'attention_mask': np.asarray([e.attention_mask for e in enc], dtype=np.int64),
                  'token_type_ids': np.asarray([e.type_ids for e in enc], dtype=np.int64)}
        starts, ends = model.run(['start_logits', 'end_logits'],
                                 {item.name: arrays[item.name] for item in model.get_inputs()})
        if (starts.shape != ends.shape or starts.shape != arrays['input_ids'].shape
                or not np.isfinite(starts).all() or not np.isfinite(ends).all()):
            raise ValueError('Unexpected reader logits for individual quote')
        for f, e, start, end in zip(batch, enc, starts, ends, strict=True):
            quote = f['statement']
            if e.overflowing or not quote:
                continue
            hit = reader.sentence_anchor(e, start, end, quote, 0, len(quote))
            if hit is not None:
                margin, left, right = hit
                origin = f['start_offset']
                out[reader.identity(f)] = (margin, origin + left, origin + right)
    return out


def options(citations, question):
    findings, ranked, contextual = reader.assess(citations, question)
    if len(findings) != 3 or not contextual:
        return findings, []
    old = findings[2]
    old_id = reader.identity(old)
    if old_id not in contextual:
        return findings, []
    held = {reader.identity(f) for f in findings}
    protected_contexts = {context for f, context, _ in ranked if reader.identity(f) in held - {old_id}}
    texts = {f['statement'].casefold() for f in findings}
    rows = []
    for f, context, _ in ranked:
        key = reader.identity(f)
        hit = contextual.get(key)
        if (key not in held and context not in protected_contexts and f['statement'].casefold() not in texts
                and hit is not None and hit[0] > 0 and not reader.anchor_is_reference(with_anchor(f, hit))):
            rows.append(f)
    shortlist = sorted(rows, key=lambda f: -contextual[reader.identity(f)][0])[:MAX_CHALLENGERS]
    if not shortlist:
        return findings, []
    isolated = isolated_anchors(question, [old, *shortlist])
    old_score = agreement(old, contextual[old_id], isolated.get(old_id)) or 0.
    trials = []
    for f in shortlist:
        key = reader.identity(f)
        hit = contextual[key]
        score = agreement(f, hit, isolated.get(key))
        if score is not None:
            # Keep the same relevance tie-break and bounded units as the prior reader.
            relevance = max(-4., min(4., f['selection_score'] - old['selection_score']))
            trials.append((with_anchor(f, hit), score - old_score, relevance))
    return findings, trials


def select(citations, findings, trials, family, threshold):
    i = reader.pick(trials, family, threshold)
    if i is None:
        return findings
    primary = [c for c in citations if c['label'] == trials[i][0]['citation']]
    selected = select_findings([trials[i][0]], primary, diversify=False)
    return findings[:2] + selected


def extract(citations, question, family, threshold):
    if threshold is None:
        return incumbent.extract(citations, question)
    findings, trials = options(citations, question)
    return select(citations, findings, trials, family, threshold)
