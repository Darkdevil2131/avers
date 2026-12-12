from ares.draft_review import DRAFT_RATIONALE, draft_excerpts, suggest_claims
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


def test_other_registered_project_draft_is_not_independent_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    check_project_drafts_are_not_independent(client(tmp_path))


def check_project_drafts_are_not_independent(api):
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from ares.evidence import Fingerprint

    root = "/projects/" + project(api)
    fingerprint = dict.fromkeys(Fingerprint.model_fields, "coating")

    def prepare(text):
        buffer = BytesIO()
        output = canvas.Canvas(buffer)
        output.drawString(40, 740, text)
        output.save()
        uploaded = api.post(root + "/sources/pdf", content=buffer.getvalue(),
                            params={"license_status": "Software test note"},
                            headers={"Content-Type": "application/pdf"}).raise_for_status().json()
        path = root + "/sources/" + uploaded["id"]
        preview = api.get(path + "/draft-excerpts").raise_for_status().json()
        [excerpt] = preview["candidates"]
        pick = {k: excerpt[k] for k in ("page", "start_offset", "end_offset")}
        pick.update(source_digest=preview["source_digest"], fingerprint=fingerprint)
        return uploaded["id"], path, pick

    _, first_path, first = prepare("The coating adhesion study reports a different pressure for the software test.")
    second_id, second_path, second = prepare("The coating adhesion note reports the calibration step for the software test.")
    result = api.post(first_path + "/draft-claims", json=first).raise_for_status().json()
    runs = root + "/runs"

    def queue():
        rid = api.post(runs, json={"question": "What does the coating adhesion note report?",
                                  "claim_id": result["id"], "mode": "evidence_only"}).raise_for_status().json()["id"]
        saved = runs + "/" + rid + "/report"
        return saved, api.get(saved).raise_for_status().json()

    saved, before = queue()
    assert second_id in {citation["source_id"] for citation in before["citations"]}
    api.post(second_path + "/draft-claims", json=second).raise_for_status()
    historical = api.get(saved).raise_for_status().json()
    assert second_id in historical["outdated_sources"]
    assert "now registered as a project draft" in historical["markdown"]
    linked = api.post(root + "/claims/" + result["id"] + "/evidence", json={
        "source_id": second_id, "start_offset": second["start_offset"], "end_offset": second["end_offset"],
        "stance": "supports", "fingerprint": fingerprint, "rationale": "Software regression for project draft status.",
    }).raise_for_status().json()
    assert linked["assessment"] != "supported"
    _, after = queue()
    assert after["retrieval"]["project_draft_inputs_excluded"]
    assert second_id not in {c["source_id"] for c in after["citations"]}
    links = after["reviewed_claim"]["evidence"]
    assert any(row["source_id"] == second_id and "draft-not-independent" in row["exclusions"] for row in links)
    assert not after["outdated_sources"]


def test_compact_measurement_is_opt_in_and_leaves_planned_targets_unflagged():
    measured = "Test group A: 2.5 MPa."
    target = "Planned target: 2.5 MPa."
    property_name = "Compressive strength"
    text = "\n\n".join((property_name, measured, target))
    page = [{"page": 1, "start": 0, "end": len(text), "method": "text_layer"}]
    assert not draft_excerpts(text, page)[0]
    rows, capped = draft_excerpts(text, page, quantitative=True)
    assert not capped
    [row] = suggest_claims(rows, quantitative=True)
    assert row["quote"] == text[row["start_offset"]:row["end_offset"]] == measured
    assert row["suggestion_reason"] == "compact_measurement"
    assert row["suggested_claim"]


def test_timed_strength_result_is_suggested_with_opt_in_only():
    reported = "The strength data show that the PET mixes remain weaker\nafter 90 days of curing."
    without_age = "The strength data show that the PET mixes remain weaker."
    forecast = "The strength data show that the PET mixes may remain weaker after 90 days."
    unrelated = "The planning data show that the final batch was catalogued after 90 days."
    text = "\n\n".join((reported, without_age, forecast, unrelated))
    page = [{"page": 1, "start": 0, "end": len(text), "method": "text_layer"}]

    excerpts, capped = draft_excerpts(text, page)
    assert len(excerpts) == 4 and not capped
    assert not any(row["suggested_claim"] for row in suggest_claims(excerpts))

    suggested = suggest_claims(excerpts, quantitative=True)
    [match] = [row for row in suggested if row["suggested_claim"]]
    assert match["quote"] == text[match["start_offset"]:match["end_offset"]] == reported
    assert match["page"] == 1
    assert match["suggestion_reason"] == "quantitative_comparison"


def test_quantitative_timed_measurement_preserves_original_page_and_span():
    # Software mechanics only. These artificial strings are not scientific results.
    measured = (
        "Sample A had a tensile strength of 4.5 MPa\nafter 6 hours.",
        "The flexural strength was 2 GPa at 3 weeks.",
    )
    controls = (
        "Sample A had a target strength of 4.5 MPa after 6 hours.",
        "The predicted tensile strength was 4 MPa at 6 hours.",
        "Sample A had a tensile strength of 4.5 MPa after 6 hours?",
        "Sample A had a tensile strength of 4.5 MPa before storage.",
        "Sample A had a tensile strength of 4.5 after 6 hours.",
        "The planned force was 4 kN at 6 hours.",
        "The invoice was 4 MPa at 6 hours.",
    )
    text = "\n\n".join(measured + controls)
    page = [{"page": 2, "start": 0, "end": len(text), "method": "text_layer"}]
    rows, capped = draft_excerpts(text, page, quantitative=True)
    assert not capped and len(rows) == len(measured + controls)
    assert not any(row["suggested_claim"] for row in suggest_claims(rows))
    matches = [row for row in suggest_claims(rows, quantitative=True) if row["suggested_claim"]]
    assert tuple(row["quote"] for row in matches) == measured
    for row in matches:
        assert row["page"] == 2 and row["suggestion_reason"] == "timed_measurement"
        assert row["quote"] == text[row["start_offset"]:row["end_offset"]]


def test_table_draft_needs_author_wording_and_preserves_literal_row(tmp_path):
    from test_pdf_documents import table_pdf
    api = client(tmp_path)
    root = f"/projects/{project(api)}"
    doc = api.post(root + '/sources/pdf', content=table_pdf(),
                   params={'license_status': 'Software fixture'},
                   headers={'Content-Type': 'application/pdf'}).raise_for_status().json()
    route = root + '/sources/' + doc['id']
    draft = api.get(route + '/draft-excerpts?page=1&quantitative=true').raise_for_status().json()
    rows = [c for c in draft['candidates'] if c.get('table_review')]
    assert len(rows) == 2
    row = rows[0]
    assert row['table_review']['headings'] == ['Sample', 'Humidity', 'Adhesion']
    selection = {k: row[k] for k in ('page', 'start_offset', 'end_offset')}
    selection['source_digest'] = draft['source_digest']
    assert api.post(route + '/draft-claims', json=selection).status_code == 422
    assert api.post(route + '/draft-claims', json=dict(selection, statement=row['quote'])).status_code == 422
    manual = dict(selection, recovered=True)
    assert any(r['start_offset'] == row['start_offset'] and r['end_offset'] == row['end_offset']
               for r in draft['page_snapshot']['table_review_regions'])
    assert api.post(route + '/draft-claims', json=manual).status_code == 422
    assert api.post(route + '/draft-batch', json={'excerpts':[manual], 'external':False}).status_code == 422
    flattened = ' '.join(row['quote'].split())
    assert api.post(route + '/draft-claims', json=dict(manual, statement=flattened)).status_code == 422
    partial = dict(manual, start_offset=manual['start_offset']+1)
    assert api.post(route + '/draft-claims', json=partial).status_code == 422
    assert api.get(root + '/claims').json() == []
    selection.update(recovered=True, statement='Review the fixture row under its stated conditions.')
    claim = api.post(route + '/draft-claims', json=selection).raise_for_status().json()
    saved = next(c for c in api.get(root + '/claims').json() if c['id'] == claim['id'])
    assert saved['statement'] == selection['statement']
    assert saved['evidence'][0]['quote'] == row['quote']
    assert saved['evidence'][0]['stance'] == 'neutral'


def test_ocr_grid_is_a_literal_manual_review_block_only():
    grid = 'Label | X | Y\nRow A | 10 | 11\nRow B | 20 | 21'
    text = 'π\n\n' + grid + '\n\nTable 4. Software fixture'
    loc = dict(page=2, method='ocr', start=3, end=len(text))
    assert not draft_excerpts(text, [loc])[0]
    rows, capped = draft_excerpts(text, [loc], quantitative=True)
    block, = [c for c in rows if 'table_review' in c]
    assert not capped and block['table_review']['headings'] == []
    assert text[block['start_offset']:block['end_offset']] == block['quote'] == grid
    assert not draft_excerpts(text, [loc], page=1, quantitative=True)[0]
    assert not draft_excerpts(text, [dict(loc, end=3+len(grid))], quantitative=True)[0]
    assert not draft_excerpts(text, [dict(loc, method='unverified_text')], quantitative=True)[0]


def test_scan_without_rulings_preserves_corruption_and_stops_before_prose():
    grid = 'Fixture ID    Output\nAlpha 1+02\nBeta 4.8'
    text = 'Table 7. Fixture\n\n' + grid + '\n\nFollowing unrelated prose.'
    loc = dict(page=1, method='ocr', start=0, end=len(text))
    rows, _ = draft_excerpts(text, [loc], quantitative=True)
    row, = [r for r in rows if 'table_review' in r]
    assert row['quote'] == grid and not row['table_review']['headings']
    for lines in ['This contains two words.\nNo data is present.\nSee page 2.',
                  'Fixture ID Output\n' + 'Alpha 1.0\n' * 90]:
        text = 'Table 7. Fixture\n\n' + lines
        candidates, _ = draft_excerpts(text, [dict(loc, end=len(text))], quantitative=True)
        assert not any('table_review' in r for r in candidates)
