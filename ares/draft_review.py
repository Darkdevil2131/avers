"""Offer exact passages from a draft for human selection, never as proof."""
import re

from .text_spans import sentence_spans

DRAFT_RATIONALE = "Author draft excerpt; records the claim under review, not independent evidence."
MAX_EXCERPTS = 100
MAX_EXCERPT_LENGTH = 600


def draft_excerpts(text, locations, page=None):
    excerpts = []
    for location in locations:
        if page is not None and page != location["page"]:
            continue
        start, end = location["start"], location["end"]
        # Replace only single line breaks from PDF wrapping. Offsets stay intact.
        folded = re.sub(r"(?<!\n)\n(?!\n)", " ", text[start:end])
        for left, right in sentence_spans(folded):
            snippet = text[start + left:start + right]
            if (not 30 <= len(snippet) <= MAX_EXCERPT_LENGTH or not snippet.endswith((".", "!", "?"))
                    or len(re.findall(r"[^\W\d_]+", snippet)) < 5):
                continue
            if len(excerpts) == MAX_EXCERPTS:
                return excerpts, True
            excerpts.append({"page": location["page"], "method": location["method"],
                             "start_offset": start + left, "end_offset": start + right, "quote": snippet})
    return excerpts, False


def draft_digest(db, project_id, claim_id):
    row = db.execute("""
        SELECT s.digest FROM evidence_links e JOIN sources s ON s.id=e.source_id
        JOIN source_details d ON d.source_id=s.id
        WHERE e.claim_id=? AND s.project_id=? AND e.stance='neutral' AND e.rationale=?
          AND d.origin='user_pdf'
        ORDER BY e.created_at,e.id LIMIT 1
        """, (claim_id, project_id, DRAFT_RATIONALE)).fetchone()
    return row["digest"] if row else None
