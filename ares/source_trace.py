"""Describe source custody conservatively; traceability is not scientific support."""

import json

from .source_artifacts import artifact_descriptor, verified_artifact

ARCHIVES = {"europepmc_fulltext", "ncbi_oai_fulltext", "ncbi_bioc_fulltext"}
NONPRIMARY = {"catalogue_record", "abstract_only", "original_unverified"}


def source_trace(origin, license_status, metadata=None):
    if origin.endswith("_metadata"):
        return {"status": "catalogue_record", "original_verified": False}
    if origin.endswith("_abstract"):
        return {"status": "abstract_only", "original_verified": False}
    if origin not in ARCHIVES | {"user_pdf"}:
        return {"status": "project_excerpt", "original_verified": False}
    try:
        document = json.loads(metadata) if isinstance(metadata, str) else metadata or {}
        descriptor = artifact_descriptor(origin, license_status, document)
        if descriptor:
            verified_artifact(descriptor, document)
            return {"status": "open_archive" if origin in ARCHIVES else "project_original",
                    "original_verified": True, "archive_sha256": descriptor["sha256"],
                    "format": descriptor["format"]}
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return {"status": "original_unverified", "original_verified": False}


def load_trace(db, source_id, origin, license_status, cache):
    if source_id not in cache:
        row = db.execute("SELECT metadata FROM documents WHERE source_id=?", (source_id,)).fetchone() if (
            origin in ARCHIVES or origin == "user_pdf") else None
        cache[source_id] = source_trace(origin, license_status, row[0] if row else None)
    return cache[source_id]


def review_exclusion(trace):
    return {"catalogue_record": "metadata-only", "abstract_only": "abstract-only",
            "original_unverified": "original-unverified"}.get(trace["status"])
