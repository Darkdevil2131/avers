from ares.draft_packet import packet_markdown
from ares.observation_provenance import compare_observation_pointers


def citation(label, doi, sha, *, programme="1366", observation="4"):
    return {"label": label, "url": f"https://doi.org/{doi}", "title": label,
            "start_offset": 10, "end_offset": 30, "digest": "f" * 64,
            "data_locations": [{"archive": "MAST", "url": "https://mast.stsci.edu",
                                "programme": programme, "observation": observation,
                                "paragraph": 1, "archived_article_sha256": sha}]}


def test_observation_comparison_requires_distinct_articles_and_complete_ids():
    first = citation("S1", "10.1234/one", "a" * 64)
    another_passage = {**first, "label": "S2"}
    alias = citation("S3", "10.1234/ONE", "c" * 64)
    duplicate_archive = citation("S4", "10.1234/mirror", "a" * 64)
    incomplete = citation("S5", "10.1234/other", "b" * 64, observation=None)
    different = citation("S6", "10.1234/other", "b" * 64, observation="5")
    missing_hash = citation("S7", "10.1234/missing", "")
    second = citation("S8", "10.1234/two", "b" * 64, programme="01366", observation="04")
    for other in (another_passage, alias, duplicate_archive, incomplete, different, missing_hash):
        assert compare_observation_pointers([first, other]) == []
    [result] = compare_observation_pointers([first, another_passage, incomplete, different, missing_hash, second])
    assert (result["programme"], result["observation"], result["citations"]) == ("1366", "4", ["S1", "S8"])
    assert "instrument may differ" in result["note"]


def test_combined_markdown_uses_projected_citations_without_source_id():
    first = citation("S1", "10.1234/one", "a" * 64)
    second = citation("S2", "10.1234/two", "b" * 64)
    third = {**first, "label": "S3"}
    report = {"assessment": "inconclusive", "summary": "No verdict", "outdated_sources": [],
              "review_links_changed": False, "evidence_next_steps": [],
              "citations": [first, second, third],
              "space_observation_review": [
                  {"citation": "S1", "reason": "Review the measurement.",
                   "observation_independence_note": "Check the exposure IDs."},
                  {"citation": "S3", "reason": "Check the exact result."},
              ],
              "shared_observation_pointers": compare_observation_pointers([first, second, third])}
    markdown = packet_markdown([{"statement": "Software fixture", "run_id": "test",
                                 "status": "completed", "location": {"page":1, "start_offset":0, "end_offset":16},
                                 "report": report}])
    assert markdown.count("Publisher data pointer:") == 2
    assert markdown.count("Shared publisher pointer:") == 1
    assert "[S1] [S2]" in markdown and "Assessment: inconclusive" in markdown
    assert "Critic · Review the measurement.\nCheck the exposure IDs." in markdown
    assert "Critic · Check the exact result." in markdown
