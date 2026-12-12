"""Software tests only: the source text and identifiers below are fixtures."""
from fastapi.testclient import TestClient

from ares.study_dependencies import audit_study_dependencies
from test_evidence import CONTEXT
from test_research import KEYS, client, project


def test_exact_links_are_transitive_replayable_and_never_independence():
    items = [
        dict(id='a', source_id='one', study_id='doi:10.5555/article', digest='a' * 64),
        dict(id='b', source_id='two', study_id='https://doi.org/10.5555/ARTICLE', digest='b' * 64),
        dict(id='c', source_id='three', study_id='NCT00000001', digest='b' * 64),
        dict(id='d', source_id='four', study_id='nct00000001', digest='d' * 64),
        dict(id='e', source_id='five', study_id='same opaque title', digest='e' * 64),
        dict(id='f', source_id='six', study_id='same opaque title', digest='f' * 64),
    ]
    audit = audit_study_dependencies(items)
    assert audit == audit_study_dependencies(reversed(items))
    assert audit['eligible_evidence_count'] == 6
    assert audit['confidence'] is None
    assert not audit['independence_verified']
    assert audit['unlinked_evidence_ids'] == ['e', 'f']
    [component] = audit['candidates']
    assert component['evidence_ids'] == ['a', 'b', 'c', 'd']
    assert component['links'] == [
        {'kind': 'publication_doi', 'identifier': '10.5555/article', 'evidence_ids': ['a', 'b']},
        {'kind': 'registered_trial', 'identifier': 'NCT00000001', 'evidence_ids': ['c', 'd']},
        {'kind': 'source_sha256', 'identifier': 'b' * 64, 'evidence_ids': ['b', 'c']},
    ]


def test_bound_does_not_publish_partial_components():
    audit = audit_study_dependencies(
        dict(id=str(i), source_id=str(i), study_id='PMC123') for i in range(101)
    )
    assert audit['truncated'] is True
    assert audit['candidates'] == audit['unlinked_evidence_ids'] == []


def test_dependency_audit_in_authenticated_end_to_end_review(tmp_path):
    api = client(tmp_path)
    prefix = f'/projects/{project(api)}'
    claims = prefix + '/claims'
    claim = api.post(claims, json={
        'statement': 'Humidity affects coating stability.', 'fingerprint': CONTEXT,
    }).json()['id']
    claim_url = f'{claims}/{claim}'

    def link(i, text, study_id, context=CONTEXT):
        source = api.post(prefix + '/sources', json={
            'url': f'https://example.org/fixture/{i}', 'title': f'Source {i}',
            'text': text, 'license_status': 'Software fixture', 'study_id': study_id,
        })
        assert source.status_code == 201
        source_id = source.json()['id']
        evidence = api.post(claim_url + '/evidence', json={
            'source_id': source_id, 'start_offset': 0, 'end_offset': len(text),
            'stance': 'supports', 'fingerprint': context,
            'rationale': 'Fixture reviewer links the selected quote.',
        })
        assert evidence.status_code == 201
        return source_id, next(item['id'] for item in evidence.json()['evidence'] if item['source_id'] == source_id)

    one = link(1, 'First source reporting a fixture measurement.', 'NCT00000001')
    two = link(2, 'A follow-up fixture reports another measurement.', 'nct00000001')
    unrelated = link(3, 'Unrelated software fixture measurement.', 'doi:10.5555/control')
    link(4, 'This mismatch cannot contribute to the audit.', 'NCT00000001',
         {**CONTEXT, 'measurement': 'different'})
    assessment = api.get(claims).json()[0]
    audit = assessment['study_dependency_audit']
    assert audit['eligible_evidence_count'] == 3
    assert audit['unlinked_evidence_ids'] == [unrelated[1]]
    assert audit['candidates'][0]['source_ids'] == sorted([one[0], two[0]])
    assert audit['candidates'][0]['links'][0]['evidence_ids'] == sorted([one[1], two[1]])
    assert assessment['assessment'] == 'supported'

    def report():
        run = api.post(prefix + '/runs', json={
            'question': 'Does humidity affect coating stability?', 'claim_id': claim,
        })
        assert run.status_code == 201
        return f"{prefix}/runs/{run.json()['id']}/report"

    original = report()
    before = api.get(original).json()
    assert before['reviewed_claim']['study_dependency_audit'] == audit
    stranger = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert stranger.get(original).status_code == 404
    retracted = api.post(f'{prefix}/sources/{one[0]}/review', json={
        'status': 'retracted', 'reason': 'Fixture retraction for lifecycle testing',
    })
    assert retracted.status_code == 200
    obsolete = api.get(original).json()
    assert obsolete['reviewed_claim']['study_dependency_audit'] == audit
    assert one[0] in obsolete['outdated_sources']
    after = api.get(report()).json()
    assert after['assessment'] == 'supported'
    rev = after['reviewed_claim']['study_dependency_audit']
    assert rev['eligible_evidence_count'] == 2
    assert rev['candidates'] == []
    assert rev['unlinked_evidence_ids'] == sorted([two[1], unrelated[1]])
