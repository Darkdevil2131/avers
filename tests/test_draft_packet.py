from io import BytesIO
from pathlib import Path
import shutil
import subprocess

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
    empty = api.get(path+"/draft-packet").raise_for_status().json()
    assert [(r["offered"], r["selected"], r["completed"]) for r in empty["coverage"]["pages"]] == [(1, 0, 0)] * 2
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
    assert [(r["selected"], r["completed"]) for r in packet["coverage"]["pages"]] == [(1, 1), (1, 0)]
    pdf = api.get(path+"/draft-packet.pdf").raise_for_status().content
    exported = " ".join(subprocess.check_output(["pdftotext", "-", "-"], input=pdf).decode().split())
    assert "Draft passage coverage" in exported and "1 offered; 1 selected; 0 completed" in exported
    assert api.app.state.engine.run_once()
    assert {x["status"] for x in api.get(path+"/draft-packet").json()["items"]}=={"completed"}


def test_draft_coverage_counts_unique_spans_and_marks_unreadable_and_capped_pages():
    from ares.draft_review import draft_excerpts, draft_review_coverage
    text = "The current unit test provides a sentence for candidate extraction. " * 102
    locations = [{"page": 1, "start": 0, "end": len(text), "method": "text_layer"}]
    first, second, *_ = draft_excerpts(text, locations)[0]
    items = [
        {"location": first, "status": "completed", "report": {
            "outdated_sources": ["old"], "review_links_changed": False}},
        {"location": first, "status": "queued"},
        {"location": second, "status": "completed", "report": {
            "outdated_sources": [], "review_links_changed": False}},
    ]
    result = draft_review_coverage(text, {"page_count": 2, "locations": locations}, items, True)
    assert result["packet_truncated"]
    assert result["pages"] == [
        {"page": 1, "extraction": "text_layer", "offered": 100, "selected": 2, "completed": 2,
         "current": 1, "offer_capped": True, "selected_outside_offered": 0, "completed_outside_offered": 0},
        {"page": 2, "extraction": None, "offered": 0, "selected": 0, "completed": 0,
         "current": 0, "offer_capped": False, "selected_outside_offered": 0, "completed_outside_offered": 0},
    ]


def test_quantitative_suggestions_are_opt_in_and_keep_original_spans(tmp_path):
    api = client(tmp_path, auto=False)
    pid = project(api)
    computed = "The runtime is reduced by a factor of 4 under the same benchmark conditions."
    forecast = "The runtime could be reduced by a factor of 4 once the new model is available."
    stream = BytesIO()
    pdf = canvas.Canvas(stream)
    pdf.drawString(40, 740, computed)
    pdf.drawString(40, 710, forecast)
    pdf.save()
    source = api.post(f"/projects/{pid}/sources/pdf", params={"license_status": "Software fixture"},
                      content=stream.getvalue(), headers={"Content-Type": "application/pdf"}).raise_for_status().json()
    path = f"/projects/{pid}/sources/{source['id']}/draft-excerpts"
    baseline = api.get(path).raise_for_status().json()
    opt_in = api.get(path, params={"quantitative": True}).raise_for_status().json()
    assert baseline["source_digest"] == opt_in["source_digest"]
    original = {c["quote"]: c for c in baseline["candidates"]}
    revised = {c["quote"]: c for c in opt_in["candidates"]}
    assert original.keys() == revised.keys() == {computed, forecast}
    assert not original[computed]["suggested_claim"]
    assert revised[computed]["suggested_claim"]
    assert revised[computed]["suggestion_reason"] == "quantitative_comparison"
    assert not revised[forecast]["suggested_claim"]
    for text in original:
        for key in ("page", "start_offset", "end_offset"):
            assert revised[text][key] == original[text][key]
