from ares.draft_review import DRAFT_RATIONALE, draft_excerpts
from test_research import KEYS, client, project


def test_paged_excerpts_keep_offsets_even_with_line_wraps():
    first = "These are software test words\nwith several wrapped terms for checking."
    second = "Another software fixture confirms the next page starts at its exact offset."
    text = first + "\n\n" + second
    locations = [{"page": 1, "start": 0, "end": len(first), "method": "text_layer"},
                 {"page": 2, "start": len(first) + 2, "end": len(text), "method": "ocr"}]
    excerpts, bounded = draft_excerpts(text, locations, page=2)
    assert not bounded and len(excerpts) == 1
    item = excerpts[0]
    assert item["quote"] == text[item["start_offset"]:item["end_offset"]] == second
    assert item["page"] == 2 and item["method"] == "ocr"
    assert draft_excerpts(text, locations, page=1)[0][0]["quote"] == first


def test_saved_pdf_excerpt_is_neutral_and_not_retrieved_as_its_own_evidence(tmp_path, monkeypatch):
    from test_pdf_documents import fixture_pdf
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    api = client(tmp_path)
    pid = project(api)
    root = f"/projects/{pid}"
    uploaded = api.post(root + "/sources/pdf", content=fixture_pdf(),
                        params={"license_status": "Software test only"},
                        headers={"Content-Type": "application/pdf"}).raise_for_status().json()
    draft_id = uploaded["id"]
    path = root + f"/sources/{draft_id}"
    draft = api.get(path + "/draft-excerpts?page=1").raise_for_status().json()
    assert api.get(path + "/draft-excerpts", headers={"Authorization": "Bearer " + KEYS["bob"]}).status_code == 404
    candidate = next(item for item in draft["candidates"] if "adhesion" in item["quote"])
    selection = {key: candidate[key] for key in ("page", "start_offset", "end_offset")}
    selection["source_digest"] = draft["source_digest"]
    assert api.post(path + "/draft-claims", json=dict(selection, source_digest="0"*64)).status_code == 409
    assert api.post(path + "/draft-claims", json=dict(selection, start_offset=selection["start_offset"]+1)).status_code == 422
    claim = api.post(path + "/draft-claims", json=selection).raise_for_status().json()
    assert claim["statement"] == candidate["quote"]
    listed = next(x for x in api.get(root + "/claims").json() if x["id"] == claim["id"])
    assert listed["evidence"][0]["stance"] == "neutral"
    assert listed["evidence"][0]["rationale"] == DRAFT_RATIONALE
    assert listed["assessment"] not in {"supported", "contradicted"}
    runs = root + "/runs"
    job = api.post(runs, json={"question": claim["statement"], "claim_id": claim["id"],
                              "mode": "evidence_only"}).raise_for_status().json()
    report = api.get(runs + f"/{job['id']}/report").raise_for_status().json()
    assert report["retrieval"]["draft_snapshot_excluded"] is True
    assert all(c["source_id"] != draft_id for c in report["citations"])
    assert report["reviewed_claim"]["evidence"][0]["quote"] == candidate["quote"]
    assert "draft-not-independent" in report["reviewed_claim"]["evidence"][0]["exclusions"]
