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


def fixture_pdf(suffix=""):
    stream = BytesIO()
    pdf = canvas.Canvas(stream)
    for line in ("The first draft sentence is only a software test fixture, not scientific evidence.",
                 "The second draft sentence must remain separate in the combined review packet."):
        pdf.drawString(40, 740, line + suffix)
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
    assert "Flagged passages by suggestion mode" in exported and "not a count of true claims" in exported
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


def test_saved_review_directions_in_combined_packet_and_pdf(tmp_path, monkeypatch):
    """Software-only integration fixture; not a scientific acceptance case."""
    from ares.evidence import Fingerprint

    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    api = client(tmp_path, auto=False)
    root = f"/projects/{project(api)}"
    saved_draft = api.post(root + "/sources/pdf", params={"license_status": "Software fixture"},
                           content=fixture_pdf(), headers={"Content-Type": "application/pdf"}).raise_for_status().json()
    path = root + "/sources/" + saved_draft["id"]
    preview = api.get(path + "/draft-excerpts").raise_for_status().json()
    excerpt = preview["candidates"][0]
    fingerprint = dict.fromkeys(Fingerprint.model_fields, "matched software test context")
    selection = {key: excerpt[key] for key in ("page", "start_offset", "end_offset")}
    selection.update(source_digest=preview["source_digest"], fingerprint=fingerprint)
    [queued] = api.post(path + "/draft-batch", json={"excerpts": [selection]}).raise_for_status().json()["runs"]
    assert api.app.state.engine.run_once()
    claim_id = queued["claim_id"]
    source_rows = {}
    for i, stance in enumerate(("supports", "supports", "supports", "supports", "contradicts", "neutral")):
        quote = f"Private software fixture quotation for link number {i}."
        title = ("Opposing" if stance == "contradicts" else stance.capitalize()) + f" fixture {i}"
        url = f"https://example.org/reviewer-source-{i}"
        saved = api.post(root + "/sources", json={
            "url": url, "title": title, "text": quote, "license_status": "Private fixture",
        }).raise_for_status().json()
        source_rows[title] = (url, quote, saved)
        api.post(root + f"/claims/{claim_id}/evidence", json={
            "source_id": saved["id"], "start_offset": 0, "end_offset": len(quote),
            "stance": stance, "fingerprint": fingerprint, "rationale": "Private reviewer rationale.",
        }).raise_for_status()

    def saved_report():
        [item] = api.get(path + "/draft-packet").raise_for_status().json()["items"]
        return item["report"]

    stale = saved_report()
    assert stale["review_links_changed"] and "reviewed_evidence" not in stale
    statement = excerpt["quote"]
    api.post(root + "/runs", json={"question": statement, "mode": "evidence_only",
                                  "claim_id": claim_id}).raise_for_status()
    assert api.app.state.engine.run_once()
    fresh = saved_report()
    assert fresh["assessment"] == "mixed"
    locators = fresh["reviewed_evidence"]
    assert "do not establish independent confirmation" in locators["scope"]
    assert not locators["snapshot_truncated"]
    groups = locators["groups"]
    assert set(groups) == {"supports", "contradicts"}
    assert groups["supports"]["count"] == 4 and len(groups["supports"]["items"]) == 3
    assert groups["contradicts"]["count"] == 1 and len(groups["contradicts"]["items"]) == 1
    for group in groups.values():
        for row in group["items"]:
            url, quote, saved = source_rows[row["title"]]
            assert row == {"title": row["title"], "url": url, "start_offset": 0,
                           "end_offset": len(quote), "digest": saved["digest"]}
    pdf = api.get(path + "/draft-packet.pdf").raise_for_status().content
    exported = " ".join(subprocess.check_output(["pdftotext", "-", "-"], input=pdf).decode().split())
    assert "Supporting evidence: 4 reviewed links (showing 3)" in exported
    assert "Opposing evidence: 1 reviewed links (showing 1)" in exported
    assert "Private reviewer rationale" not in exported and "Private software fixture quotation" not in exported
    assert api.get(path + "/draft-packet", headers={"Authorization": "Bearer " + KEYS["bob"]}).status_code == 404


def test_suggestion_coverage_distinguishes_modes_unique_saved_spans_and_pending():
    from ares.draft_review import draft_excerpts, draft_review_coverage

    standard = "The specimen showed a measurable response under controlled software-test conditions."
    quantitative = "The runtime is reduced by a factor of 4 under the same benchmark conditions."
    compact = "Flexural strength: 23.2 MPa."
    text = "\n\n".join((standard, quantitative, compact))
    locate = [{"page": 1, "start": 0, "end": len(text), "method": "text_layer"}]
    rows, _ = draft_excerpts(text, locate, quantitative=True)
    assert [item["quote"] for item in rows] == [standard, quantitative, compact]
    items = [
        {"location": rows[0], "status": "completed",
         "report": {"outdated_sources": ["old"], "review_links_changed": False}},
        {"location": rows[0], "status": "queued"},
        {"location": rows[1], "status": "running"},
    ]
    result = draft_review_coverage(text, {"page_count": 1, "locations": locate}, items, True)
    assert result["packet_truncated"]
    assert result["suggestions"] == [
        {"page": 1,
         "standard": {"suggested": 1, "selected": 1, "completed": 1, "current": 0,
                      "not_in_packet": 0, "offer_capped": False},
         "quantitative": {"suggested": 3, "selected": 2, "completed": 1, "current": 0,
                          "not_in_packet": 1, "offer_capped": False}}
    ]
    assert "not a count of true claims" in result["suggestions_scope"]


@pytest.mark.parametrize("external", [False, True])
def test_draft_retry_is_explicit_and_idempotent(tmp_path, monkeypatch, external):
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    check_draft_retry(client(tmp_path, auto=False), external)


def check_draft_retry(api, external):
    from concurrent.futures import ThreadPoolExecutor

    root = f"/projects/{project(api)}"
    original = fixture_pdf()
    def upload():
        return api.post(root+"/sources/pdf", content=original, headers={"Content-Type": "application/pdf"},
                        params={"license_status": "Software fixture"}).raise_for_status().json()["id"]

    path = root+"/sources/"+upload()
    other_path = root+"/sources/"+api.post(
        root+"/sources/pdf", content=fixture_pdf(" Other draft."), headers={"Content-Type": "application/pdf"},
        params={"license_status": "Software fixture", "title": "Other draft"},
    ).raise_for_status().json()["id"]
    draft = api.get(path+"/draft-excerpts").raise_for_status().json()
    selection = {k: draft["candidates"][0][k] for k in ("page", "start_offset", "end_offset")}
    body = {"external": external, "excerpts": [{**selection, "source_digest": draft["source_digest"]}]}
    [old] = api.post(path+"/draft-batch", json=body).raise_for_status().json()["runs"]
    original_run = root+"/runs/"+old["run_id"]
    retry = "/draft-reviews/"+old["run_id"]+"/retry"
    assert api.post(path+retry, json={"external": external}).status_code == 409
    assert api.post(original_run+"/cancel").raise_for_status().json()["status"] == "cancelled"
    assert api.post(path+"/draft-batch", json=body).raise_for_status().json()["jobs_created"] == 0
    assert api.post(path+retry, json={"external": not external}).status_code == 409
    assert api.post(path+retry, json={"external": external}, headers={
        "Authorization": "Bearer "+KEYS["bob"]}).status_code == 404
    assert other_path != path
    assert api.post(other_path+retry, json={"external": external}).status_code == 404
    [entry] = api.get(path+"/draft-packet").json()["items"]
    assert entry["status"] == "cancelled" and entry["retry"] == {"external": external}

    def click_retry(_):
        return api.post(path+retry, json={"external": external}).raise_for_status().json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(click_retry, range(4)))
    new, *_ = results
    assert results == [new] * 4
    assert new["claim_id"] == old["claim_id"] and new["run_id"] != old["run_id"]
    [entry] = api.get(path+"/draft-packet").json()["items"]
    assert entry["status"] == "queued" and entry["run_id"] == new["run_id"] and "retry" not in entry
    assert original == api.get(path+"/original.pdf").raise_for_status().content
    before = api.get(original_run).json()
    after = api.get(root+"/runs/"+new["run_id"]).json()
    assert before["status"] == "cancelled" and after["status"] == "queued"
    assert before["question"] == after["question"] and bool(after["crossref"]) == external
    assert len(api.get(root+"/runs").json()) == 2
    if not external:
        assert api.app.state.engine.run_once()
        [entry] = api.get(path+"/draft-packet").json()["items"]
        assert entry["status"] == "completed"
        assert entry["report"]["assessment"] == "inconclusive"
        assert api.post(path+"/draft-reviews/"+new["run_id"]+"/retry", json={}).status_code == 409


def test_draft_retry_after_worker_failure_keeps_original_claim(tmp_path, monkeypatch):
    from ares import research

    api = client(tmp_path, auto=False)
    root = f"/projects/{project(api)}"
    saved = api.post(root+"/sources/pdf", content=fixture_pdf(), headers={"Content-Type": "application/pdf"},
                     params={"license_status": "Software fixture"}).raise_for_status().json()
    path = root+"/sources/"+saved["id"]
    offered = api.get(path+"/draft-excerpts").json()
    selection = {k: offered["candidates"][0][k] for k in ("page", "start_offset", "end_offset")}
    [queued] = api.post(path+"/draft-batch", json={"excerpts": [dict(selection, source_digest=offered["source_digest"])]}
                       ).raise_for_status().json()["runs"]

    def fail(*args, **kwargs):
        raise RuntimeError("Simulated worker failure for a software retry test")

    with monkeypatch.context() as scoped:
        scoped.setattr(research, "hybrid_search", fail)
        with pytest.raises(RuntimeError, match="software retry test"):
            api.app.state.engine.execute(queued["run_id"])

    [failed] = api.get(path+"/draft-packet").json()["items"]
    assert failed["status"] == "failed"
    retry = path+"/draft-reviews/"+queued["run_id"]+"/retry"
    new = api.post(retry, json={}).raise_for_status().json()
    assert new["claim_id"] == queued["claim_id"]
    assert api.app.state.engine.run_once()
    [completed] = api.get(path+"/draft-packet").json()["items"]
    assert completed["status"] == "completed" and completed["run_id"] == new["run_id"]
    assert api.get(root+"/runs/"+queued["run_id"]).json()["status"] == "failed"


def test_draft_packet_keeps_specialist_and_critic_separate_and_withholds_stale_checks(tmp_path, monkeypatch):
    """Exercise the actual queue and report routes using a software-only source."""
    from test_research import source

    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    api = client(tmp_path, auto=False)
    pid = project(api)
    root = f"/projects/{pid}"
    original = fixture_pdf()
    saved = api.post(root + "/sources/pdf", content=original, params={"license_status": "Software fixture"},
                     headers={"Content-Type": "application/pdf"}).raise_for_status().json()
    target = source(api, pid, "The concrete specimen showed improved stability under the standard curing conditions.")
    draft = root + "/sources/" + saved["id"]
    preview = api.get(draft + "/draft-excerpts").raise_for_status().json()
    excerpt = preview["candidates"][0]
    selection = {key: excerpt[key] for key in ("page", "start_offset", "end_offset")}
    selection.update(source_digest=preview["source_digest"],
                     fingerprint={"subject": "concrete", "outcome": "stability", "conditions": "standard curing"})
    claim = api.post(draft + "/draft-claims", json=selection).raise_for_status().json()
    run = api.post(root + "/runs", json={
        "question": "How did the concrete specimen stability change under standard curing?",
        "mode": "evidence_only", "claim_id": claim["id"],
    }).raise_for_status().json()
    assert api.app.state.engine.run_once()
    report = api.get(root + f"/runs/{run['id']}/report").raise_for_status().json()

    def packet():
        [item] = api.get(draft + "/draft-packet").raise_for_status().json()["items"]
        return item["report"]

    def pdf_text():
        pdf = api.get(draft + "/draft-packet.pdf").raise_for_status().content
        return " ".join(subprocess.check_output(["pdftotext", "-", "-"], input=pdf).decode().split())

    view = packet()
    assert view["assessment"] == report["assessment"] == "inconclusive"
    assert view["domain_specialist"]["domain"] == "technology_materials"
    [candidate] = view["domain_specialist"]["candidates"]
    [challenge] = view["domain_provenance_critic"]["candidates"]
    assert candidate == {key: value for key, value in report["domain_specialist"]["candidates"][0].items()
                         if key != "source_id"}
    assert challenge == report["domain_provenance_critic"]["candidates"][0]
    assert challenge["exact_span"] and "independent_corroboration_not_established" in challenge["review_needed"]
    assert set(candidate) == {"citation", "start_offset", "end_offset", "checks"}
    assert set(challenge) == {"citation", "start_offset", "end_offset", "exact_span", "review_needed"}
    assert "Domain specialist" in pdf_text() and "Provenance Critic" in pdf_text()
    assert api.get(draft + "/original.pdf").raise_for_status().content == original
    outsider = {"Authorization": "Bearer " + KEYS["bob"]}
    assert api.get(draft + "/draft-packet", headers=outsider).status_code == 404
    assert api.get(draft + "/draft-packet.pdf", headers=outsider).status_code == 404

    api.post(root + "/sources/" + target["id"] + "/review", json={
        "status": "retracted", "reason": "Test stale-source handling",
    }).raise_for_status()
    stale = packet()
    assert stale["outdated_sources"] == [target["id"]]
    assert "domain_specialist" not in stale and "domain_provenance_critic" not in stale
    exported = pdf_text()
    assert "evidence or review records changed" in exported
    assert "Domain specialist" not in exported and "Provenance Critic" not in exported
