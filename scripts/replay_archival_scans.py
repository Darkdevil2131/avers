"""Authenticated development replay with the unmodified NASA originals."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from ares.api import create_app

checks = [
    ("19720021187", "5a8299e8f0988e6c6077c467917337a1fd43032bc41e35aff14de940a9a2cca5",
     34, 13, "Surface Areas and the BET Parameters", "15401,48", "Surface Area", "0.40"),
    ("19780014063", "1420c076da516a86961ee27b7005a0a86286d520950f785c21a5d8f5dd3b486d",
     25, 22, "Lunar Mare", "8.0 - 11.3", "Number of Craters per Bin", "91"),
]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("directory", type=Path, help="Directory containing the two original NTRS PDFs")
parser.add_argument("--baseline", action="store_true", help="Require the historical native-text misclassification")
args = parser.parse_args()
directory = args.directory
rows = []
with TemporaryDirectory() as work:
    token, outsider = "a"*40, "b"*40
    h = {"Authorization": "Bearer " + token}
    o = {"Authorization": "Bearer " + outsider}
    app = create_app(Path(work)/"ares.sqlite", {"researcher": token, "outsider": outsider}, auto_process=False)
    with TestClient(app, headers=h) as api:
        for ident, digest, pages, page, scope, row, col, checked_value in checks:
            raw = (directory/f"{ident}.pdf").read_bytes()
            assert hashlib.sha256(raw).hexdigest() == digest
            project = api.post("/projects", json={"name": f"NASA public scan {ident}"}).raise_for_status().json()["id"]
            prefix = "/projects/" + project + "/sources"
            upload = api.post(prefix+"/pdf", headers={"Content-Type":"application/pdf"}, content=raw,
                              params={"license_status":"NASA NTRS: Work of the US Gov. Public Use Permitted.",
                                      "title":f"NASA NTRS {ident}", "study_id":f"https://ntrs.nasa.gov/citations/{ident}"})
            if not upload.is_success:
                raise AssertionError(upload.text)
            assert upload.json()["page_count"] == pages
            url = prefix + "/" + upload.json()["id"]
            meta = api.get(url+"/document").raise_for_status().json()
            assert base64.b64decode(meta["original_content_base64"],validate=True)==raw
            assert api.get(url+"/original.pdf").raise_for_status().content == raw
            assert api.get(url+"/original.pdf",headers=o).status_code == 404
            excerpt = api.get(url+"/draft-excerpts",params={"page":page,"quantitative":True}).raise_for_status().json()
            view = excerpt["page_snapshot"]
            lookup = api.get(url+"/pdf-table-cell",params={"page":page,"table":"I","scope":scope,"row":row,"column":col}).raise_for_status().json()
            assert lookup["status"] == "inconclusive" and "value" not in lookup
            if args.baseline:
                assert view["method"] == "text_layer"
            else:
                assert view["method"] == "ocr" and view["ocr_origin"] == "embedded_scan_text"
                assert lookup["reason_code"] == "parser_uncertain"
                assert meta["table_extraction"]["embedded_ocr_pages"] == pages
                assert all(c["method"] == "ocr" for c in excerpt["candidates"])
            assert api.get(url+"/draft-excerpts",headers=o).status_code == 404
            rows.append({
                "artifact":f"https://ntrs.nasa.gov/citations/{ident}","archive_sha256":digest,"pages":pages,
                "tested_page": page, "row": row, "column": col, "visually_checked_value":checked_value,
                "abstention":lookup,"page_classification":view["method"],"ocr_origin":view.get("ocr_origin"),
                "total_image_backed_pages":meta["table_extraction"].get("embedded_ocr_pages", 0),
                "exact_text_has_candidate":str(checked_value) in view["text"] if checked_value else None,
                "snapshot_digest":excerpt["source_digest"],"text_count":len(view["text"]),
                "candidate_methods":sorted({c["method"] for c in excerpt["candidates"]}),
                "download_matches_original":True,"outsider_denied":True,
            })
print(json.dumps(rows,indent=2))
