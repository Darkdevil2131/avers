"""Describe source custody conservatively; traceability is not scientific support."""

import json
import re

from .source_artifacts import artifact_descriptor, verified_artifact
from .source_rights import ARCHIVE_ORIGINS, BY_ORIGIN, Content, validated_snapshot

ARCHIVES = ARCHIVE_ORIGINS
NONPRIMARY = {"catalogue_record", "abstract_only", "original_unverified"}


def source_trace(origin, license_status, metadata=None):
    route = BY_ORIGIN.get(origin)
    try:
        document = json.loads(metadata) if isinstance(metadata, str) else metadata or {}
        if not isinstance(document, dict):
            document = {}
    except (ValueError, TypeError):
        document = {}

    def with_rights(trace, licence=None):
        rights = validated_snapshot(origin, document.get("source_rights"), licence=licence)
        return {**trace, "source_rights": rights} if rights else trace

    if origin.endswith("_metadata") or (route and route.content == Content.METADATA):
        return with_rights({"status": "catalogue_record", "original_verified": False})
    if origin.endswith("_abstract") or (route and route.content == Content.ABSTRACT):
        return with_rights({"status": "abstract_only", "original_verified": False}, document.get("license_url"))
    if origin not in ARCHIVES | {"user_pdf"}:
        return {"status": "project_excerpt", "original_verified": False}
    try:
        descriptor = artifact_descriptor(origin, license_status, document)
        if descriptor:
            verified_artifact(descriptor, document)
            verified = {"status": "open_archive" if origin in ARCHIVES else "project_original",
                        "original_verified": True, "archive_sha256": descriptor["sha256"],
                        "format": descriptor["format"]}
            # Only original-policy archives have a PMCID matched at ingestion.
            # Uploaded PDFs and user-supplied source labels cannot assert it.
            pmcid = document.get("requested_pmcid")
            if origin in ARCHIVES and isinstance(pmcid, str) and re.fullmatch(r"PMC[0-9]{1,12}", pmcid):
                verified["archive_pmcid"] = pmcid
            return with_rights(verified, document.get("license"))
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return {"status": "original_unverified", "original_verified": False}


def load_trace(db, source_id, origin, license_status, cache):
    if source_id not in cache:
        row = db.execute("SELECT metadata FROM documents WHERE source_id=?", (source_id,)).fetchone() if (
            origin in BY_ORIGIN or origin == "user_pdf") else None
        cache[source_id] = source_trace(origin, license_status, row[0] if row else None)
    return cache[source_id]


def review_exclusion(trace):
    return {"catalogue_record": "metadata-only", "abstract_only": "abstract-only",
            "original_unverified": "original-unverified"}.get(trace["status"])
