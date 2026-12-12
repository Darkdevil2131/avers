"""Fabricated strings exercise software mechanics only."""
import hashlib
import pytest

from ares import measurement_scope, quantity_review as qr, replay

CLAIM = "The compressive strength of B_2% was 14.7 MPa after 14 days."
BODY = ("At 14 days, the compressive strength was recorded "
        "(14.6 MPa for mix B_2% and 22 MPa for mix A_0%).")


def packet(statement=CLAIM, text=BODY):
    digest = hashlib.sha256(text.encode()).hexdigest()
    source = dict(source_id="src", citation="S1", start_offset=0, end_offset=len(text))
    reference = dict(source, digest=digest, quote=text)
    citation = dict(reference, label="S1", body_paragraphs=[[0, len(text)]],
                    source_trace=dict(original_verified=True, format="xml", archive_sha256="b"*64))
    return dict(reviewed_claim=dict(statement=statement), citations=[citation],
                findings=[dict(source, statement=text)], execution=dict(quantity_review=qr.POLICY))


def test_decimal_delta_uses_exact_arm_and_one_age():
    report = packet()
    row, = qr.review_steps(report)
    assert '14.6 − 14.7 = -0.1 MPa' in row['observed']
    assert row['quote'] == BODY
    for interval in ('7 days', '7–14 days', '7 to 14 days', '14 days and 3 weeks'):
        assert not qr.review_steps(packet(CLAIM.replace('14 days', interval)))
    assert not qr.review_steps(packet(CLAIM.replace('B_2%', 'C_2%')))
    assert not qr.review_steps(packet(CLAIM.replace('MPa', 'kPa')))
    assert not qr.review_steps(packet(text=BODY.replace('A_0%', 'B_2%')))
    assert not qr.review_steps(packet(text=BODY.replace('14 days', '14 days and 28 days')))


@pytest.mark.parametrize("change", ["predicted", "not", "approximately", "previous", "≤"])
def test_ambiguous_quote_is_not_a_measurement(change):
    assert not qr.review_steps(packet(text=change+' '+BODY))


def test_no_abstract_or_unverified_or_duplicate():
    r = packet()
    r['findings'] *= 2
    assert len(qr.review_steps(r)) == 1
    c = r['citations'][0]
    c['abstract_ranges'] = [[0, 4]]
    assert not qr.review_steps(r)
    c['abstract_ranges'] = []
    c['source_trace']['original_verified'] = False
    assert not qr.review_steps(r)
    assert not qr.review_steps(packet(text=BODY.replace('MPa','mPa')))


def test_wavelength_order_needs_same_target_instrument_and_epoch():
    ask = 'MIRI observed Star-A with two filters on 2 May 2001 at 3 and 5 micrometres.'
    text = 'We observed Star-A with MIRI on May 2, 2001 using filters (5 and 3 µm).'
    step, = qr.review_steps(packet(ask, text))
    assert 'longer wavelength is 5 µm' in step['observed']
    for bad in ['Star-B', 'Star-Ab']:
        assert not qr.review_steps(packet(ask.replace('Star-A',bad), text))
    for old,new in [('2001','2002'), ('MIRI','NIRCam'), ('µm','nm')]:
        assert not qr.review_steps(packet(ask, text.replace(old,new)))


def test_paired_rates_require_bound_body_quote():
    q = 'Mean steps per day for smartphone and pedometer in adults.'
    text = 'Mean smartphone recorded 3,002 (SD 42) steps per day and pedometer recorded 3,300 steps per day.'
    r = packet(q, text)
    assert not qr.review_steps(r)
    lead = dict(r['citations'][0], policy=measurement_scope.BODY_POLICY, archive_sha256='b'*64)
    r['retrieval'] = dict(paired_body_results=[lead])
    step, = qr.review_steps(r)
    assert '= -298 steps/day' in step['observed']
    lead['archive_sha256'] = 'c'*64
    assert not qr.review_steps(r)
    assert qr._rates(q, text.replace('3,300','many')) is None


def test_tampered_arithmetic_cannot_be_replayed():
    r = packet()
    r['evidence_next_steps'] = qr.review_steps(r)
    r['evidence_next_steps'][0]['observed'] = 'edited'
    bundle = dict(format=replay.FORMAT, report=r, saved_markdown='test',
                  sources=dict(src=dict(text=BODY, digest=r['citations'][0]['digest'])))
    with pytest.raises(ValueError, match="quantity"):
        replay.replay_markdown(bundle)


def test_review_replay_is_available_without_model_packages():
    import subprocess
    import sys
    subprocess.run([sys.executable, '-S', '-c',
                    'from ares.quantity_review import review_steps; from ares.replay import replay_markdown'],
                   check=True)


def test_draft_quantity_excerpt_obeys_citation_reuse_without_changing_replay():
    from ares.draft_revision import draft_next_steps
    r = packet()
    r['evidence_next_steps'] = review = qr.review_steps(r)
    citation = r['citations'][0]
    citation.update(origin='ncbi_oai_fulltext', url='https://pmc.ncbi.nlm.nih.gov/articles/PMC1/',
                    license_status='unspecified')
    assert 'quote' not in draft_next_steps(r)[0]
    assert review[0]['quote'] == BODY
    citation['license_status'] = 'https://creativecommons.org/licenses/by/4.0/'
    assert draft_next_steps(r)[0]['quote'] == BODY
    citation['digest'] = 'f'*64
    assert 'quote' not in draft_next_steps(r)[0]


def test_offline_order_keeps_slots_and_source_fixed():
    from copy import deepcopy
    from scripts.evaluate_body_order import body_order
    report = packet()
    match = report['findings'][0]
    report['findings'] = [dict(match, statement='Other fixture.', end_offset=14), match]
    saved = deepcopy(report)
    assert body_order(report) == [1, 0]
    assert report == saved
    report['findings'].append(match)
    assert body_order(report) == [0, 1, 2]
    report['findings'].pop()
    report['findings'][0]['source_id'] = 'other'
    assert body_order(report) == [0, 1]
