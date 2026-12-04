# PET masonry veneer subject-gate replay

A user-selected draft claim called the 1.48 MPa result **compressive** strength.
The [published masonry veneer study](https://pubmed.ncbi.nlm.nih.gov/36904362/)
reports it as four-point **flexural** strength and reports compressive strength
of 3.96 MPa in its abstract. The report was inconclusive even though the
relevant licensed article was present in the project.

The gate checked the contiguous user phrase “PET masonry veneer,” while
the article title puts the specimen before the material and pluralizes it.
The narrow alias now accepts those forms in a single title or passage. It
still rejects a material term alone, a different polymer, a different
specimen, and a match assembled across separate fields. This is a subject
match, never a measurement or scientific verdict.

## Paired real-archive replay

Two CC BY 4.0 NCBI OAI archives were verified by paper identity, DOI and
license: PMC10006951 (veneer study) and PMC11547433 (different unreinforced
concrete study). Both were preloaded into a fresh disposable project. The
same authenticated PDF upload and queue job ran through LangGraph with
lexical retrieval; outside search was disabled.

| Result | Before | After |
| --- | --- | --- |
| Citation set | Empty | Only the veneer study |
| Candidates excluded by the subject check | 6 | 3 |
| Exact paired-value passage in checked citations | No | No |
| Automated claim assessment | Inconclusive | Inconclusive |
| Findings replay and unchanged original PDF | Verified | Verified |

This fixes a source eligibility error. It does not yet retrieve the exact
paired-value passage for that question or flag the swapped measurement. It
does not establish live discovery, a contradiction, or cross-domain accuracy.

To reproduce, download the two licensed records from the
[PMC OAI service](https://pmc.ncbi.nlm.nih.gov/tools/oai/), then run:

```sh
PYTHONPATH=. python scripts/masonry_subject_replay.py \
  --veneer /tmp/PMC10006951.xml --concrete /tmp/PMC11547433.xml --expect patched
```

Copy the runner into a disposable checkout of main at `ac53de7` and use
`--expect baseline` for the before run. Do not use a preloaded replay as a
measurement of autonomous article discovery.
