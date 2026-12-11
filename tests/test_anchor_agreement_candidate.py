"""Mechanical controls; no fabricated scientific acceptance."""
from scripts import anchor_agreement_candidate as candidate
from scripts.evaluate_anchor_agreement import METRICS, choose


def test_agreement_needs_same_positive_original_coordinates():
    row = {'start_offset': 100, 'statement': 'The measured result was 17.2.'}
    assert candidate.agreement(row, (5., 124, 128), (3., 124, 128)) == 3.
    assert candidate.agreement(row, (5., 124, 128), (3., 125, 128)) is None
    assert candidate.agreement(row, (5., 124, 128), (0., 124, 128)) is None
    assert candidate.agreement(row, (5., 124, 128), None) is None
    assert candidate.agreement(row, (5., 124, 200), (3., 124, 200)) is None


def test_structured_reference_cannot_qualify_even_when_views_agree():
    row = {'start_offset': 12, 'statement': 'Results are in sec:table.'}
    assert candidate.agreement(row, (5., 27, 36), (6., 27, 36)) is None


def test_choose_protects_broad_and_exact_hits_and_needs_an_exact_gain():
    blank = dict.fromkeys(METRICS, False)
    gain = dict(blank, extractive_any=True)
    broad = dict(blank, paragraph_any=True)
    old = [(blank, [(None, 3., 0.)], [gain])]
    assert choose(old)[1] == 2.
    assert choose([(blank, [(None, 3., 0.)], [broad])])[1] is None
    assert choose(old + [(broad, [(None, 3., 0.)], [blank])])[1] is None
    assert choose(old + [(gain, [(None, 3., 0.)], [blank])])[1] is None


def test_disabled_policy_keeps_existing_findings(monkeypatch):
    base = [dict(original=True)]
    monkeypatch.setattr(candidate.incumbent, 'extract', lambda citations, question: base)
    assert candidate.extract([], 'evidence', 'reader_margin', None) is base
