"""Control the candidate pool; the archived full-text workflow is replayed separately."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ares.exposure import extract_exposure
from ares.retrieval import _backfill_lab_test


CASES = json.loads((Path(__file__).resolve().parents[1] / "benchmarks/materials_exposure.json").read_text())
METHOD = next(case["text"] for case in CASES["cases"] if case["id"] == "paint-lab-tolerances")
QUESTION = "What testing temperature and relative humidity were used for coating performance tests under laboratory conditions?"


def passage(source_id, text, start=0):
    return {"source_id": source_id, "study_id": source_id, "digest": source_id,
            "origin": "ncbi_oai_fulltext", "start_offset": start, "end_offset": start + len(text), "text": text}


def candidate_search(monkeypatch, extra):
    calls = []
    def search(db, project_id, query, **options):
        calls.append((project_id, query, options))
        return extra
    # Offset expansion is independently tested. These test records are already exact sentences.
    monkeypatch.setattr("ares.retrieval.expand_passages", lambda _db, rows: rows)
    return SimpleNamespace(search=search), calls


def test_recovers_tolerance_quote_without_displacing_a_distinct_study(monkeypatch):
    original = [passage("paint", "Introduction."), passage("film", "Separate context."),
                passage("paint", "Other paint experiments.", 200)]
    expected = passage("paint", METHOD, 600)
    storage, calls = candidate_search(monkeypatch, [passage("outside", METHOD), expected])
    recovered, audit = _backfill_lab_test(storage, None, "tenant", QUESTION, original, 3, "draft")
    assert recovered == original[:2] + [expected]
    assert audit == {"lab_test_backfill": "archived-methods-v1"}
    assert extract_exposure(expected["text"], expected["start_offset"]) == {}
    assert len(calls) == 1
    assert calls[0][0] == "tenant"
    assert calls[0][2] == dict(limit=16, exclude_digest="draft", exclude_draft_inputs=True)


@pytest.mark.parametrize("question,already_present", [
    (QUESTION.replace("testing temperature", "conditioning temperature"), False),
    (QUESTION.replace("under laboratory conditions", "in the field"), False),
    (QUESTION, True),
])
def test_does_not_search_when_inapplicable_or_already_found(monkeypatch, question, already_present):
    original = [passage("paint", METHOD if already_present else "Introduction.")]
    storage, calls = candidate_search(monkeypatch, [])
    assert _backfill_lab_test(storage, None, "tenant", question, original, 2, "draft") == (original, {})
    assert not calls


def test_does_not_evict_distinct_study_or_combine_different_sentences(monkeypatch):
    original = [passage("paint", "Introduction."), passage("film", "Separate context.")]
    split = passage("paint", "Coating tests used laboratory conditions at 23 °C. Humidity was 50%RH.")
    storage, calls = candidate_search(monkeypatch, [split])
    assert _backfill_lab_test(storage, None, "tenant", QUESTION, original, 2, "draft") == (original, {})
    assert not calls
    assert _backfill_lab_test(storage, None, "tenant", QUESTION, original, 3, "draft") == (original, {})
    assert len(calls) == 1
