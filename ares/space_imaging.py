"""Bounded discovery and exact methods recovery for Bayer-designated systems."""
import re

from .source_trace import load_trace
from .space_review import normalized
from .text_spans import sentence_spans

POLICY = "bayer-system-imaging-method-v1"
# Explicit component A only. Do not treat a companion's name as the host.
_BAYER_PRIMARY = re.compile(
    r"((?i:alf|bet|gam|del|eps|zet|eta|the|iot|kap|lam|mu|nu|xi|omi|pi|rho|sig|tau|ups|phi|chi|psi|ome)"
    r" (?i:and|aqr|ara|boo|car|cen|cet|cmi|cru|cyg|eri|gru|ind|lep|lyr|oph|ori|pav|peg|phe|pic|psc|sco|sgr|tau|tuc|uma|vir)) A"
)
_MIRI = re.compile(r"\b(?:miri|mid infrared instrument)\b")
_CORONAGRAPH = re.compile(r"\bcoronagraph(?:ic|y)?\b")
_OBSERVED = re.compile(r"\b(?:we observed|we imaged|was observed|were observed|was imaged|were imaged)\b")
_FILTER = re.compile(r"\b(?:filter|filters|wavelength|wavelengths)\b")


def target(question, context):
    """Only reuse a structured subject also named explicitly in the consented query."""
    subject = " ".join(context.get("subject", "").split())
    if (not _BAYER_PRIMARY.fullmatch(subject)
            or not _MIRI.search(normalized(context.get("measurement", "")))
            or not _CORONAGRAPH.search(normalized(context.get("study_design", "")))):
        return None
    query = normalized(question)
    if _MIRI.search(query) and _CORONAGRAPH.search(query) and names_host(query, normalized(subject)):
        return subject
    return None


def names_host(text, subject):
    return bool(re.search(r"\b" + re.escape(subject) + r"\b(?! [b-h]\b)", text))


def discovery_query(subject):
    # Only canonical, allowlisted characters can reach this provider expression.
    if not _BAYER_PRIMARY.fullmatch(subject):
        raise ValueError("Unsupported Bayer primary designation")
    return f'"{subject}" AND (MIRI OR JWST)'


def methods_span(text, subject):
    """Select a complete author-reported methods sentence, not a model discussion."""
    subject = normalized(subject)
    for start, end in sentence_spans(text[:250_000]):
        sentence = text[start:end]
        if not 50 <= len(sentence) <= 600 or not sentence.endswith("."):
            continue
        plain = normalized(sentence)
        if (names_host(plain, subject) and _MIRI.search(plain) and _CORONAGRAPH.search(plain)
                and _OBSERVED.search(plain) and _FILTER.search(plain)):
            return start, end
    return None


def recover(db, passages, subject):
    """Reuse one already selected authoritative archive, preserving exact offsets."""
    origins = {"europepmc_fulltext", "ncbi_oai_fulltext"}
    seen = set()
    for passage in passages:
        source = passage["source_id"]
        if passage["origin"] not in origins or source in seen:
            continue
        seen.add(source)
        trace = load_trace(db, source, passage["origin"], passage.get("license_status"), {})
        if not trace["original_verified"] or trace["format"] != "xml":
            continue
        row = db.execute("SELECT text FROM sources WHERE id=?", (source,)).fetchone()
        if not row or not (span := methods_span(row[0], subject)):
            continue
        start, end = span
        # Reuse the matched original's metadata, but remove ranks and retrieval
        # boundaries that described the earlier candidate, not the new span.
        recovered = {k: v for k, v in passage.items() if k not in {
            "id", "rank", "passage_index", "retrieval_score", "semantic_similarity", "rerank_score",
            "retrieved_start_offset", "retrieved_end_offset",
        }}
        recovered.update(start_offset=start, end_offset=end, text=row[0][start:end], imaging_methods_policy=POLICY)
        # Keep all other studies and respect the existing passage cap.
        return [recovered, *(p for p in passages if p is not passage)], True
    return passages, False
