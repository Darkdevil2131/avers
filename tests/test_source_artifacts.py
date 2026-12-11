import base64
import hashlib

import pytest

from ares.source_artifacts import artifact_descriptor, verified_artifact
from test_research import KEYS, client, project, run, source

RAW = b"<article><body>Software test bytes, not scientific evidence.</body></article>"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"


def meta():
    return {"original_sha256": hashlib.sha256(RAW).hexdigest(),
            "original_xml_base64": base64.b64encode(RAW).decode(),
            "identity_status": "matched", "license": LICENSE}


def test_public_original_requires_source_origin_identity_and_approved_license():
    document = meta()
    desc = artifact_descriptor("europepmc_fulltext", LICENSE, document)
    assert desc["access"] == "open_archive"
    assert verified_artifact(desc, document) == RAW
    assert artifact_descriptor("user_supplied", LICENSE, document) is None
    assert artifact_descriptor("europepmc_fulltext", "Unknown", document) is None
    assert artifact_descriptor("europepmc_fulltext", LICENSE, dict(document, identity_status="not_reported")) is None
    with pytest.raises(ValueError, match="integrity"):
        verified_artifact(desc, dict(document, original_xml_base64=base64.b64encode(b"different").decode()))


def test_report_download_is_citation_scoped_tenant_scoped_and_integrity_checked(tmp_path, monkeypatch):
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    api = client(tmp_path)
    pid = project(api)
    storage = api.app.state.storage
    with storage.connect() as db:
        cited = storage.add_source(db, pid, {
            "url": "https://example.org/archive", "text": "Humidity reduced coating stability in the software fixture.",
            "license_status": LICENSE, "origin": "europepmc_fulltext", "document": meta(),
        }, "alice")["id"]
        corrupt = storage.add_source(db, pid, {
            "url": "https://example.org/damaged", "text": "Humidity affects coating stability in another software fixture.",
            "license_status": LICENSE, "origin": "europepmc_fulltext",
            "document": dict(meta(), original_sha256="0" * 64),
        }, "alice")["id"]
        uncited = storage.add_source(db, pid, {
            "url": "https://example.org/unrelated", "text": "Elephants inhabit savannas.",
            "license_status": LICENSE, "origin": "europepmc_fulltext", "document": meta(),
        }, "alice")["id"]
    user_source = source(api, pid)
    rid = run(api, pid)
    root = f"/projects/{pid}/runs/{rid}"
    report = api.get(root + "/report").raise_for_status().json()
    manifest = {row["source_id"]: row for row in report["source_manifest"]}
    assert manifest[cited]["original"]["format"] == "xml"
    assert manifest[user_source["id"]]["original"] is None
    assert all("original_xml_base64" not in row for row in report["source_manifest"])
    path = root + f"/sources/{cited}/original"
    response = api.get(path).raise_for_status()
    assert response.content == RAW
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert api.get(path, headers={"Authorization": "Bearer " + KEYS["bob"]}).status_code == 404
    assert api.get(root + f"/sources/{uncited}/original").status_code == 404
    assert corrupt in manifest
    assert api.get(root + f"/sources/{corrupt}/original").status_code == 409
    structured = f"/projects/{pid}/sources"
    approved = api.get(f"{structured}/{cited}/document").raise_for_status().json()
    assert base64.b64decode(approved["original_xml_base64"]) == RAW
    assert api.get(f"{structured}/{cited}/document",
                   headers={"Authorization": "Bearer " + KEYS["bob"]}).status_code == 404
    blocked = api.get(f"{structured}/{corrupt}/document").raise_for_status().json()
    assert blocked["identity_status"] == "matched"
    assert "original_xml_base64" not in blocked


def test_structured_source_retains_metadata_without_verified_archive(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    with api.app.state.storage.connect() as db:
        article = api.app.state.storage.add_source(db, pid, {
            "url": "https://example.org/unconfirmed-archive",
            "text": "Software fixture for retained normalized source metadata.",
            "license_status": LICENSE, "origin": "europepmc_fulltext",
            "document": dict(meta(), identity_status="not_reported", locations=[]),
        }, "alice")["id"]
    reply = api.get(f"/projects/{pid}/sources/{article}/document").raise_for_status().json()
    assert reply["identity_status"] == "not_reported"
    assert reply["locations"] == []
    assert "original_xml_base64" not in reply


def test_document_archive_size_is_specific_to_the_uploaded_pdf():
    from ares.pdf_documents import PDF_BYTES
    raw = b'x' * PDF_BYTES
    document = {'original_format':'pdf', 'original_sha256':hashlib.sha256(raw).hexdigest(),
                'original_content_base64':base64.b64encode(raw).decode()}
    descriptor = artifact_descriptor('user_pdf', 'Private test fixture', document)
    assert descriptor['access'] == 'project_upload'
    assert verified_artifact(descriptor, document) == raw
    assert artifact_descriptor('user_supplied', 'Private test fixture', document) is None
    # Base64 can have the same encoded length for 10 MB and 10 MB + 1 byte.
    document['original_content_base64'] = base64.b64encode(raw + b'x').decode()
    with pytest.raises(ValueError, match='export budget'):
        verified_artifact(descriptor, document)
    public_document = dict(meta(), original_xml_base64=document['original_content_base64'])
    assert artifact_descriptor('europepmc_fulltext', LICENSE, public_document) is None
