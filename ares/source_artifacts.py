"""Describe and verify stored originals without embedding file bytes in reports."""
import base64
import binascii
import hashlib
import re

from .source_rights import ALLOWED_LICENSE, BIOC_LICENSES
from .pdf_documents import PDF_BYTES

MAX_BASE64_BYTES = 6_000_000
MAX_PDF_BASE64_BYTES = 4 * ((PDF_BYTES + 2) // 3)
SHA256 = re.compile(r"[0-9a-f]{64}")


def artifact_descriptor(origin, license_status, document):
    digest = document.get("original_sha256", "")
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        return None
    fmt = document.get("original_format")
    content, xml = document.get("original_content_base64"), document.get("original_xml_base64")
    xml_identity = ((origin == "europepmc_fulltext" and fmt is None and document.get("identity_status") == "matched")
                    or (origin == "ncbi_oai_fulltext" and fmt == "oai_pmh_jats"
                        and document.get("envelope_identity") == "matched"))
    if (origin == "user_pdf" and fmt == "pdf"
            and isinstance(content, str) and len(content) <= MAX_PDF_BASE64_BYTES):
        return {"format": "pdf", "sha256": digest, "access": "project_upload"}
    if (xml_identity and isinstance(xml, str) and len(xml) <= MAX_BASE64_BYTES
            and isinstance(license_status, str) and ALLOWED_LICENSE.fullmatch(license_status)
            and document.get("license") == license_status):
        return {"format": "xml", "sha256": digest, "access": "open_archive"}
    if (origin == "ncbi_bioc_fulltext" and fmt == "bioc_json" and document.get("identity_status") == "matched"
            and isinstance(content, str) and len(content) <= MAX_BASE64_BYTES
            and isinstance(document.get("license"), str) and document["license"] in BIOC_LICENSES
            and license_status == document["license"] + " (NCBI BioC license metadata)"):
        return {"format": "bioc.json", "sha256": digest, "access": "open_archive"}
    return None


def verified_artifact(descriptor, document):
    key = "original_xml_base64" if descriptor["format"] == "xml" else "original_content_base64"
    encoded = document[key]
    pdf = descriptor["format"] == "pdf"
    limit = MAX_PDF_BASE64_BYTES if pdf else MAX_BASE64_BYTES
    if len(encoded) > limit:
        raise ValueError("Stored source archive exceeds the export budget")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Stored source archive did not decode") from exc
    if pdf and len(content) > PDF_BYTES:
        raise ValueError("Stored source archive exceeds the export budget")
    if hashlib.sha256(content).hexdigest() != descriptor["sha256"]:
        raise ValueError("Stored source archive failed integrity verification")
    return content
