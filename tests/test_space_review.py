import pytest

from ares.space_review import examine, review

CLAIM = {'subject': 'WASP-39b', 'variable': 'sulfur dioxide',
         'measurement': 'MIRI', 'study_design': 'transmission spectroscopy',
         'conditions': 'successive primary transits'}


def passage(label, quote):
    return {'label': label, 'source_id': 'a', 'study_id': '10.1234/example', 'quote': quote,
            'start_offset': 0, 'end_offset': len(quote), 'space_observation': examine({'quote': quote}, CLAIM)}


def test_space_context_and_critic_require_a_reviewed_direction_and_group_one_study():
    primary = passage('S1', 'MIRI reports SO₂ in the transmission spectrum of WASP-39b.')
    other = passage('S2', 'NIRSpec reports CO₂ in the transmission spectrum of WASP-39b.')
    assert primary['space_observation'] == {
        'object': 'reported', 'quantity': 'reported', 'instrument': 'reported',
        'method': 'reported', 'conditions': 'unknown',
    }
    assert [entry['decision'] for entry in review([primary, other], None)] == [
        'insufficient_evidence', 'context_mismatch',
    ]
    links = {'evidence': [{'source_id': 'a', 'stance': 'contradicts', 'start_offset': 0,
                           'end_offset': 9, 'exclusions': []}]}
    decisions = review([primary, other], links)
    assert decisions[0]['decision'] == 'reviewed_opposition'
    assert decisions[1]['decision'] == 'context_mismatch'
    assert all(entry['reused_study'] for entry in decisions)
    assert all(entry['observation_independence'] == 'unknown' for entry in decisions)


def test_critic_separates_shared_publisher_pointers_from_unknown_independence():
    quote = 'MIRI reports SO₂ in the transmission spectrum of WASP-39b.'
    pointer = {'archive': 'MAST', 'programme': '1366', 'observation': '4'}
    citations = [
        {**passage(label, quote), 'source_id': label, 'study_id': '10.1234/' + label,
         'data_locations': [{**pointer, 'observation': observation, 'archived_article_sha256': digest * 64}]}
        for label, observation, digest in [('S1', '4', 'a'), ('S2', '04', 'b'),
                                           ('S3', '3', 'c'), ('S4', None, 'd')]
    ]
    citations.append({**citations[1], 'label': 'S5'})
    decisions = review(citations, None)
    assert [entry['observation_independence'] for entry in decisions] == [
        'shared_publisher_pointer', 'shared_publisher_pointer', 'unknown', 'unknown', 'shared_publisher_pointer',
    ]
    assert all(entry['decision'] == 'insufficient_evidence' for entry in decisions)
    assert [entry['citation'] for entry in decisions if entry['reused_study']] == ['S2', 'S5']


def test_queued_space_context_ranker_replays_exact_findings(tmp_path, monkeypatch):
    from ares.replay import verify_findings
    from test_draft_packet import fixture_pdf
    from test_research import client, project, source

    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    api = client(tmp_path, auto=False)
    root = f"/projects/{project(api)}"
    pid = root.rsplit("/", 1)[1]
    text = "MIRI reports sulfur dioxide in the transmission spectrum of WASP-39b."
    source(api, pid, text)
    draft = api.post(root + "/sources/pdf", content=fixture_pdf(), params={"license_status": "Software fixture"},
                     headers={"Content-Type": "application/pdf"}).raise_for_status().json()
    path = root + "/sources/" + draft["id"]
    offered = api.get(path + "/draft-excerpts").raise_for_status().json()
    span = offered["candidates"][0]
    run = api.post(path + "/draft-batch", json={"excerpts": [{
        **{key: span[key] for key in ("page", "start_offset", "end_offset")},
        "source_digest": offered["source_digest"], "fingerprint": CLAIM,
        "statement": text,
    }]}).raise_for_status().json()["runs"][0]["run_id"]
    assert api.app.state.engine.run_once()
    bundle = api.get(root + f"/runs/{run}/replay.json").raise_for_status().json()
    assert bundle["report"]["findings"][0]["method"] == "space-observation-context-v1"
    assert bundle["report"]["execution"]["finding_postprocessor"] == "space-observation-context-v1"
    replay = verify_findings(bundle)
    assert replay["match"] and replay["model_identity_verified"]
    bundle["report"]["reviewed_claim"]["fingerprint"]["measurement"] = ""
    with pytest.raises(ValueError, match="Space ranking context"):
        verify_findings(bundle)
