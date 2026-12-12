"""Offer exact passages from a draft for human selection, never as proof."""
import re

from .draft_tables import table_excerpts
from .study_identifiers import study_identifier
from .text_spans import sentence_spans

_WASP_TARGET = re.compile(r"\bwasp ([0-9]{1,6}) ?([b-z])\b")

# A bounded materials alias, not fuzzy matching. Accept only the complete
# material + specimen phrase; keep the material and specimen in one field.
_PET_VENEER_SUBJECT = re.compile(r"(?:recycled )?pet masonry veneers?")
_PET_VENEER_MENTION = re.compile(
    r"\b(?:pet masonry veneers?|masonry veneers? with (?:recycled )?pet)\b"
)

DRAFT_RATIONALE = "Author draft excerpt; records the claim under review, not independent evidence."
# Used only against source aliases s/d already scoped to the authorized project.
DRAFT_INPUT_EXISTS = """(coalesce(d.origin,'')='user_pdf' AND EXISTS (
    SELECT 1 FROM evidence_links draft_link JOIN claims draft_claim ON draft_claim.id=draft_link.claim_id
    WHERE draft_claim.project_id=s.project_id AND draft_link.source_id=s.id
      AND draft_link.stance='neutral' AND draft_link.rationale=?
))"""

MAX_EXCERPTS = 100
MAX_EXCERPT_LENGTH = 600
_OBSERVATION = re.compile(
    r"\b(?:detect(?:s|ed|ion)?|observ(?:es|ed|ation)|measur(?:es|ed|ement)|"
    r"report(?:s|ed)|show(?:s|ed)|contain(?:s|ed)|increas(?:es|ed)|decreas(?:es|ed)|"
    r"chang(?:es|ed)|var(?:ies|ied)|exceed(?:s|ed)|demonstrat(?:es|ed))\b", re.I,
)

_CLASSIFICATION = re.compile(
    r"^The [^.!?]{3,120}\b(?:is|was|are|were)\s+(?:an?|the)\s+[^.!?]{3,160}\.$", re.I,
)


_QUANTITY = re.compile(r"(?<!\w)\d+(?:[.,]\d+)*(?!\w)")
_RATIO = re.compile(r"\b(?:factor of|fold change of)\s+\d+(?:[.,]\d+)*\b", re.I)
_COMPARISON = re.compile(
    r"\b(?:compared (?:to|with)|versus|relative to|reduc(?:e|es|ed|tion)|"
    r"improv(?:e|es|ed|ement)|higher than|lower than|larger than|smaller than)\b", re.I
)
_NON_RESULT = re.compile(
    r"\b(?:may|might|could|would|will|expected to|aims? to|hypothesi[sz]e[sd]?|"
    r"propos(?:e|ed|es) to|planned to|we plan to)\b", re.I
)
_TIMED_STRENGTH_RESULT = re.compile(
    r"^(?:the\s+)?strength (?:data|results) show that .+?\b"
    r"(?:remain(?:s|ed)?|was|were)\s+(?:weaker|stronger)\s+"
    r"(?:after|at)\s+\d+(?:[.,]\d+)?\s+(?:hours?|days?|weeks?|months?|years?)\b",
    re.I,
)

# A single reported value can be a claim even without a comparator. Only
# flag it for triage; neither its number nor its timing is evidence.
_TIMED_MEASUREMENT = re.compile(
    r"\b(?i:had (?:a )?(?:(?:compressive|flexural|tensile|shear) )?strength of|"
    r"(?:compressive|flexural|tensile|shear) strength was) "
    r"\d+(?:[.,]\d+)? (?:Pa|kPa|MPa|GPa) "
    r"(?i:at|after) \d+(?:[.,]\d+)? (?i:hours?|days?|weeks?|months?|years?)\b"
)
_UNCONFIRMED = re.compile(r"\b(?:predicted|simulated|projected|expected|assumed|estimated|hypothetical)\b", re.I)


_COMPACT_MEASUREMENT = re.compile(
    r"(?P<label>[A-Za-z0-9][A-Za-z0-9 %()/_–-]{1,55}):\s*"
    r"[+−-]?\d+(?:[.,]\d+)?(?:\s*\(?±\s*\d+(?:[.,]\d+)?\)?)?\s+"
    r"(?:Pa|kPa|MPa|GPa|N|kN)\.?",
    re.ASCII,
)
_PLANNED_LABEL = re.compile(r"\b(?:target|goal|planned|nominal|limit|requirement|threshold|specification)\b", re.I)


def compact_measurement(text: str) -> bool:
    """Recognize a compact material-test row for optional human triage."""
    match = _COMPACT_MEASUREMENT.fullmatch(text) if len(text) <= 100 else None
    return bool(match and re.search(r"[A-Za-z]", match["label"]) and not _PLANNED_LABEL.search(match["label"]))


def _quantitative_comparison(text: str) -> bool:
    # A reported strength comparison can be tied to a test age even when
    # both measured values are absent from the sentence.
    return not _NON_RESULT.search(text) and (
        bool(_TIMED_STRENGTH_RESULT.search(text)) or (
            bool(_COMPARISON.search(text))
            and (bool(_RATIO.search(text)) or len(set(_QUANTITY.findall(text))) >= 2)
        )
    )


_QUALIFICATION = re.compile(
    r"\b(?:no (?:statistically )?significant (?:difference|association|effect|change)s?"
    r"|(?:did|was|were) not (?:differ|detect|observe|significant|associated)"
    r"|(?:may|might|could) be (?:due to|attributed to|explained by)"
    r"|(?:cannot|could not) be (?:designed|determined|excluded|inferred|established|confirmed)"
    r"|(?:further|additional) [^.?!]{1,65} (?:are|is) (?:needed|required))\b", re.I)
# An image-only page may lose the full stop after a parenthesized statistic.
_OCR_STAT = re.compile(r"\(p\s*[<=>]\s*0?\.\d+\)$", re.I)
_SECTION = re.compile(r"[A-Z][A-Za-z -]{2,55}\n[ \t]*(?=[A-Z])")


def suggest_claims(excerpts, *, quantitative=False):
    """Flag exact passages for human triage; leave the default policy unchanged."""
    results = []
    for excerpt in excerpts:
        if quantitative and excerpt.get("table_review"):
            results.append(dict(excerpt, suggested_claim=True, suggestion_reason="table_review"))
            continue
        text = " ".join(excerpt["quote"].split())
        base = bool(_OBSERVATION.search(excerpt["quote"]) or _CLASSIFICATION.fullmatch(text))
        compact = quantitative and compact_measurement(text)
        extra = quantitative and not base and _quantitative_comparison(text)
        timed = (quantitative and not base and not extra and bool(_TIMED_MEASUREMENT.search(text))
                 and not any(pattern.search(text) for pattern in (_NON_RESULT, _PLANNED_LABEL, _UNCONFIRMED)))
        qualifier = quantitative and bool(_QUALIFICATION.search(text))
        suggested = not text.endswith("?") and (base or extra or compact or timed or qualifier)
        result = {**excerpt, "suggested_claim": suggested}
        if suggested and compact:
            result["suggestion_reason"] = "compact_measurement"
        elif suggested and extra:
            result["suggestion_reason"] = "quantitative_comparison"
        elif suggested and timed:
            result["suggestion_reason"] = "timed_measurement"
        elif suggested and qualifier and not base:
            result["suggestion_reason"] = "qualification"
        results.append(result)
    return results


def _original_regions(location, start, end):
    geometry = location.get("reading_order") or {}
    lines = geometry.get("lines") or []
    if not lines or not lines[0]["start"] <= start < end <= lines[-1]["end"]:
        return {}
    boxes = [row["bbox"] for row in lines if row["start"] < end and row["end"] > start]
    return {"original_regions": {"method": geometry["method"], "units": "PDF points, top-left origin",
                                 "line_boxes": boxes}} if boxes else {}


def draft_table_review_regions(text, locations, page):
    """Bounded detected row/block intervals; no new table cells or claim wording."""
    spans = {(row["start_offset"], row["end_offset"])
             for row in table_excerpts(text, locations, page, MAX_EXCERPT_LENGTH)}
    return [{"start_offset": start, "end_offset": end} for start, end in sorted(spans)]


def recover_excerpt(text, locations, page, start, end):
    """Recover only a bounded contiguous span of the checked page snapshot."""
    location = next((item for item in locations if item["page"] == page), None)
    if (location and location["start"] <= start < end <= location["end"]
            and 8 <= end - start <= MAX_EXCERPT_LENGTH and len(text[start:end].strip()) >= 8):
        return {"quote": text[start:end], "page": page, "start_offset": start, "end_offset": end,
                **_original_regions(location, start, end)}


def screen_draft_citation(citation, fingerprint):
    """Audit context in the passage; only the explicit subject is a gate."""
    def normalized(value):
        return " " + " ".join(re.findall(r"[^\W_]+", value.casefold())) + " "

    text = normalized(citation["title"] + " " + citation["quote"])
    fields = ("subject", "measurement", "study_design", "conditions")
    context = {field: "present" if normalized(fingerprint[field]) in text else "unconfirmed"
               for field in fields if fingerprint.get(field, "").strip()}
    # Publishers format this catalogue suffix either attached or separated.
    # Compare the complete number and letter in one field, never fuzzy-match
    # a host-star mention, a sibling planet or words across title and passage.
    subject = normalized(fingerprint.get("subject", "")).strip()
    wasp_target = _WASP_TARGET.fullmatch(subject)
    if wasp_target:
        target = wasp_target.groups()
        context["subject"] = "present" if any(
            found.groups() == target
            for field in ("title", "quote")
            for found in _WASP_TARGET.finditer(normalized(citation[field]))
        ) else "unconfirmed"
    elif _PET_VENEER_SUBJECT.fullmatch(subject):
        context["subject"] = "present" if any(
            _PET_VENEER_MENTION.search(normalized(citation[field]))
            for field in ("title", "quote")
        ) else "unconfirmed"
    return context



def draft_excerpts(text, locations, page=None, *, quantitative=False):
    excerpts = []
    for location in locations:
        if page is not None and page != location["page"]:
            continue
        start, end = location["start"], location["end"]
        # Replace only single line breaks from PDF wrapping. Offsets stay intact.
        folded = re.sub(r"(?<!\n)\n(?!\n)", " ", text[start:end])
        for left, right in sentence_spans(folded):
            snippet = text[start + left:start + right]
            if quantitative and _QUALIFICATION.search(" ".join(snippet.split())):
                # Split only a numbered heading on its own line. Keep the
                # source slice literal and avoid rewriting OCR punctuation.
                header = _SECTION.match(snippet)
                if header and re.search(r"(?:^|\n)[ \t]*\d{1,2}\.\s*$", text[start:start + left]):
                    left += header.end()
                    snippet = text[start + left:start + right]
            compact = quantitative and compact_measurement(" ".join(snippet.split()))
            ocr_stat = (quantitative and location["method"] == "ocr" and _OCR_STAT.search(snippet)
                        and _QUALIFICATION.search(" ".join(snippet.split())))
            if not compact and (not 30 <= len(snippet) <= MAX_EXCERPT_LENGTH or not (ocr_stat or snippet.endswith((".", "!", "?")))
                    or len(re.findall(r"[^\W\d_]+", snippet)) < 5):
                continue
            if len(excerpts) == MAX_EXCERPTS:
                return excerpts, True
            excerpts.append({"page": location["page"], "method": location["method"],
                             "start_offset": start + left, "end_offset": start + right, "quote": snippet,
                             **_original_regions(location, start + left, start + right)})
    if quantitative:
        # Preserve the original prose order and offer budget.
        seen = {(r['start_offset'], r['end_offset']) for r in excerpts}
        for row in table_excerpts(text, locations, page, MAX_EXCERPT_LENGTH):
            key = row['start_offset'], row['end_offset']
            if key in seen:
                continue
            if len(excerpts) >= MAX_EXCERPTS:
                return excerpts, True
            seen.add(key)
            excerpts.append(row)
    return excerpts, False


def layout_review(text, metadata):
    """Flag potential omissions. A caption or numeric grid is not a verified cell."""
    result = []
    pages = {loc['page']: loc for loc in metadata['locations']}
    for page in range(1, metadata['page_count'] + 1):
        loc = pages.get(page)
        if not loc:
            result.append({"page": page, "reasons": ["no_readable_text"]})
            continue
        value = text[loc["start"]:loc["end"]]
        reasons = []
        if loc["method"] == "ocr":
            reasons.append("ocr_check_original")
        if loc["method"] == "unverified_text":
            reasons.append("layout_unverified_check_original")
        if re.search(r"\bTable\s+\d+\b", value, re.I) or any(
                t["page"] == page for t in metadata.get("tables", [])):
            reasons.append("table_or_reference_check_cells")
        if loc.get("reading_order"):
            reasons.append("column_prose_recovered_check_original")
        if sum(bool(re.search(r"\S[ \t]{5,}\S", line)) for line in value.splitlines()) >= 3:
            reasons.append("possible_interleaved_columns")
        if reasons:
            result.append({"page": page, "reasons": reasons})
    return result


def draft_review_coverage(text, metadata, items, packet_truncated):
    """Measure only exact offered passages and currently visible packet reports."""
    selected, complete, current = set(), set(), set()
    for item in items:
        loc = item["location"]
        key = loc["page"], loc["start_offset"], loc["end_offset"]
        selected.add(key)
        if item["status"] == "completed" and item.get("report"):
            complete.add(key)
            report = item["report"]
            if not report["outdated_sources"] and not report["review_links_changed"]:
                current.add(key)
    by_page = {location["page"]: location for location in metadata["locations"]}
    pages, suggestions = [], []
    for page in range(1, metadata["page_count"] + 1):
        loc = by_page.get(page)
        offered, capped = draft_excerpts(text, [loc]) if loc else ([], False)
        spans = {(page, row["start_offset"], row["end_offset"]) for row in offered}
        outside = {span for span in selected if span[0] == page} - spans
        quantitative_offered, quantitative_capped = (
            draft_excerpts(text, [loc], quantitative=True) if loc else ([], False))
        suggestion_modes = {"page": page}
        for mode, candidates, mode_cap in (
            ("standard", offered, capped), ("quantitative", quantitative_offered, quantitative_capped),
        ):
            suggested = {
                (page, row["start_offset"], row["end_offset"])
                for row in suggest_claims(candidates, quantitative=mode == "quantitative")
                if row["suggested_claim"]
            }
            suggestion_modes[mode] = {
                "suggested": len(suggested),
                "selected": len(suggested & selected),
                "completed": len(suggested & complete),
                "current": len(suggested & current),
                "not_in_packet": len(suggested - selected),
                "offer_capped": mode_cap,
            }
        suggestions.append(suggestion_modes)
        pages.append({
            "page": page,
            "extraction": loc["method"] if loc else None,
            "offered": len(spans),
            "selected": len(spans & selected),
            "completed": len(spans & complete),
            "current": len(spans & current),
            "offer_capped": capped,
            "selected_outside_offered": len(outside),
            "completed_outside_offered": len(outside & complete),
        })
    return {
        "pages": pages,
        "suggestions": suggestions,
        "layout_review": layout_review(text, metadata),
        "suggestions_scope": (
            "Counts exact extracted passages flagged by each suggestion mode. "
            "Not in this packet does not mean never reviewed if the packet is truncated. "
            "Suggestions are not a count of true claims or a measure of claim recall."
        ),
        "packet_truncated": packet_truncated,
        "scope": (
            "Counts unique exact passages offered by the default text extraction rules and reports in this packet. "
            "A completed run is not a verified finding. Unextracted text, figures, tables, and missed claims "
            "are not measured."
        ),
    }


def draft_provenance(db, project_id, claim_id):
    return db.execute("""
        SELECT s.digest, d.study_id, e.quote FROM evidence_links e JOIN sources s ON s.id=e.source_id
        JOIN source_details d ON d.source_id=s.id
        WHERE e.claim_id=? AND s.project_id=? AND e.stance='neutral' AND e.rationale=?
          AND d.origin='user_pdf'
        ORDER BY e.created_at,e.id LIMIT 1
        """, (claim_id, project_id, DRAFT_RATIONALE)).fetchone()



def draft_digest(db, project_id, claim_id):
    draft = draft_provenance(db, project_id, claim_id)
    return draft["digest"] if draft else None


def matches_draft(draft, source):
    if draft is None:
        return False
    study = study_identifier(draft["study_id"])
    return draft["digest"] == source["digest"] or (
        bool(study) and study in {study_identifier(source["study_id"]), study_identifier(source["url"])}
    )
