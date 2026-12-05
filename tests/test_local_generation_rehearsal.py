"""Software fixtures for the local generation proof, not scientific data."""
import pytest

from scripts.local_generation_rehearsal import MODEL_HASH, verified_generation


def generation(**overrides):
    result = {"status": "completed", "paid_api_calls": 0, "model_sha256": MODEL_HASH,
              "generation_seconds": 1.5, "peak_process_rss_kib": 50}
    result.update(overrides)
    return result


def test_verified_generation_requires_real_pinned_attempt_metrics():
    okay, metrics = verified_generation(generation())
    assert okay and metrics == [{"status": "completed", "model_sha256": MODEL_HASH,
                                 "generation_seconds": 1.5, "peak_process_rss_kib": 50}]


@pytest.mark.parametrize("overrides", [
    {"status": "rejected"},
    {"status": "not_requested"},
    {"model_sha256": "c"*64},
    {"generation_seconds": 0},
    {"generation_seconds": True},
    {"peak_process_rss_kib": 0},
    {"paid_api_calls": 1},
    {"paid_api_calls": False},
    {"initial_attempt": {"status": "rejected", "model_sha256": "a"*64}},
])
def test_completed_job_or_unverified_attempt_is_not_success(overrides):
    assert not verified_generation(generation(**overrides))[0]


def test_cpu_setting_is_explicitly_bounded():
    from ares.local_reasoner import reasoner_threads
    assert reasoner_threads("2") == 2
    assert reasoner_threads("4") == 4
    for value in ("0", "-1", "5", "all", " 2"):
        with pytest.raises(ValueError, match="ARES_REASONER_CPU_THREADS"):
            reasoner_threads(value)
