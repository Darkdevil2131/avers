from io import BytesIO
from pathlib import Path
import shutil

import pytest

from ares.pdf_export import FONT_PATH
from reportlab.pdfgen import canvas
from test_research import KEYS, client, project

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("pdfinfo","pdftotext","pdftoppm","tesseract","prlimit"))
    or not Path(FONT_PATH).is_file(), reason="PDF tools are required for the API test"
)


def fixture_pdf():
    stream = BytesIO()
    pdf = canvas.Canvas(stream)
    for line in ("The first draft sentence is only a software test fixture, not scientific evidence.",
                 "The second draft sentence must remain separate in the combined review packet."):
        pdf.drawString(40, 740, line)
        pdf.showPage()
    pdf.save()
    return stream.getvalue()


def test_draft_batch_is_atomic_retry_safe_and_keeps_unfinished_claims(tmp_path, monkeypatch):
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    api = client(tmp_path, auto=False)
    pid = project(api)
    root = f"/projects/{pid}"
    source = api.post(root+"/sources/pdf", params={"license_status":"Software fixture"},
                      content=fixture_pdf(),headers={"Content-Type":"application/pdf"}).raise_for_status().json()
    path = root + "/sources/" + source["id"]
    draft = api.get(path+"/draft-excerpts").raise_for_status().json()
    picks = [{**{key:c[key] for key in ("page","start_offset","end_offset")},
              "source_digest":draft["source_digest"]} for c in draft["candidates"]]
    assert len(picks)==2
    assert api.post(path+"/draft-batch",json={"excerpts":[picks[0],picks[0]]}).status_code==422
    invalid = [picks[0],dict(picks[1],page=40)]
    assert api.post(path+"/draft-batch",json={"excerpts":invalid}).status_code==422
    assert api.get(root+"/claims").json()==[] and api.get(root+"/runs").json()==[]
    body={"excerpts":picks}
    result = api.post(path+"/draft-batch",json=body).raise_for_status().json()
    assert result["jobs_created"]==2
    retry = api.post(path+"/draft-batch",json=body).raise_for_status().json()
    assert retry["jobs_created"]==0
    assert {x["run_id"] for x in retry["runs"]}=={x["run_id"] for x in result["runs"]}
    assert api.app.state.engine.run_once()
    packet = api.get(path+"/draft-packet").raise_for_status().json()
    assert {x["status"] for x in packet["items"]}=={"completed","queued"}
    completed = next(i for i in packet["items"] if i["status"]=="completed")
    assert completed["report"]["assessment"]=="inconclusive" and completed["report"]["citations"]==[]
    assert api.get(path+"/draft-packet",headers={"Authorization":"Bearer "+KEYS["bob"]}).status_code==404
    assert api.get(path+"/draft-packet.pdf").raise_for_status().content.startswith(b"%PDF-")
    assert api.app.state.engine.run_once()
    assert {x["status"] for x in api.get(path+"/draft-packet").json()["items"]}=={"completed"}
