"""Strict evidence-stage scoring for the public SciFact development evaluator."""


def _source_layout(sentences):
    offsets, cursor = [], 0
    for sentence in sentences:
        offsets.append((cursor, cursor + len(sentence)))
        cursor += len(sentence) + 1  # The evaluator joins source sentences with one space.
    return " ".join(sentences), offsets


def _contains(left, right, span):
    return left <= span[0] < span[1] <= right


def diagnose_evidence(claim, corpus, report):
    """Require a full annotated sentence at its original position and study."""
    layouts = {}
    expected = {}
    for document, groups in claim.get("evidence", {}).items():
        _, spans = layouts.setdefault(document, _source_layout(corpus[document]["abstract"]))
        expected[document] = {spans[index] for group in groups for index in group["sentences"]}

    citations_by_label = {}
    passage_match = False
    for citation in report["citations"]:
        document = citation["study_id"]
        if document not in layouts:
            layouts[document] = _source_layout(corpus[document]["abstract"])
        source, _ = layouts[document]
        left, right = citation["start_offset"], citation["end_offset"]
        if not 0 <= left < right <= len(source) or source[left:right] != citation["quote"]:
            raise ValueError("Saved citation does not match its corpus span")
        label = citation["label"]
        if label in citations_by_label:
            raise ValueError("Duplicate citation label")
        citations_by_label[label] = citation
        passage_match |= any(_contains(left, right, span) for span in expected.get(document, ()))

    selected_matches = []
    for finding in report["findings"]:
        citation = citations_by_label.get(finding["citation"])
        left, right = finding["start_offset"], finding["end_offset"]
        if (citation is None or finding["source_id"] != citation["source_id"]
                or not citation["start_offset"] <= left < right <= citation["end_offset"]):
            raise ValueError("Finding does not belong to its cited source span")
        document = citation["study_id"]
        source, _ = layouts[document]
        if source[left:right] != finding["statement"]:
            raise ValueError("Finding text does not match its corpus span")
        selected_matches.append(any(_contains(left, right, span) for span in expected.get(document, ())))

    documents = {c["study_id"] for c in citations_by_label.values()}
    if not expected:
        stage = "unannotated"
    elif selected_matches and selected_matches[0]:
        stage = "first_match"
    elif any(selected_matches):
        stage = "later_match"
    elif passage_match:
        stage = "selector_miss"
    elif set(expected) & documents:
        stage = "passage_miss"
    else:
        stage = "source_miss"
    return {"stage": stage, "complete_rationale_matches": selected_matches}


def paired_selector_counts(current, candidate):
    """Count gains and regressions on the same annotated case."""
    results = {}
    for metric, matches in [('first', lambda row: bool(row and row[0])), ('any', any)]:
        before, after = matches(current), matches(candidate)
        results[metric + '_matches'] = after
        results[metric + '_gains'] = after and not before
        results[metric + '_regressions'] = before and not after
    return results


def reserve_shadow_slot(primary, alternate):
    """Hold rank 1 and offer the alternate's first finding within a three-item cap."""
    ordered = [*primary[:1], *alternate[:1], *primary[1:]]
    deduped, seen = [], set()
    for finding in ordered:
        key = finding["source_id"], finding["start_offset"], finding["end_offset"]
        if key not in seen:
            deduped.append(finding)
            seen.add(key)
    return deduped[:3]
