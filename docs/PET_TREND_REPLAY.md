# PET compression trend: paired archived replay

This development test reproduces the retrieval miss on baseline `ac53de7`
(PR #80) without external discovery. The same authenticated draft queue,
LangGraph worker, lexical retrieval and OAI inputs are used on both builds.
The independent negative control here means a different article and mix,
not independent corroboration of the target trend.

| Open primary study and question | Baseline | Patched |
| --- | --- | --- |
| [PMC11547433](https://pmc.ncbi.nlm.nih.gov/articles/PMC11547433/), generic shredded PET coarse-aggregate trend | No exact citation or finding | Exact citation; first finding at extracted character offsets 19999–20113 |
| Same study, 90-day strength comparison | Inconclusive; no exact trend finding | Inconclusive; no trend policy or exact trend finding |
| [PMC10006951](https://pmc.ncbi.nlm.nih.gov/articles/PMC10006951/), different PET masonry-veneer formulation | No trend match | No trend match or trend backfill |

All six reports remain inconclusive, replay exactly, and preserve original
PDF bytes. The 90-day run can still cite generally related material; the
7/28-day trend does not support that claim. The recovered text is an author
result candidate, not a verdict, independent evidence, or a frozen benchmark.
No external inference or provider search is involved.

## Reproduce

Install the repo's locked Python dependencies and PDF tools. Save the official
OAI records (licensed CC BY 4.0) and run on the patched checkout:

```sh
for id in 11547433 10006951; do
  curl -fsSL "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai:pubmedcentral.nih.gov:$id" -o "/tmp/PMC$id.xml"
done
PYTHONPATH=. python scripts/pet_trend_replay.py --expect patched \
  --target-archive /tmp/PMC11547433.xml --negative-archive /tmp/PMC10006951.xml
```

To reproduce the baseline, invoke the same script by absolute path from a
checkout of `ac53de7` with `PYTHONPATH=.` and `--expect baseline`. The script
validates PMCID, DOI, reuse terms and archive fingerprints and optionally
writes the full metrics with `--output /tmp/replay.json`.

Observed archive SHA-256:

- PMC11547433: `616d23fea401f26d4b9fe0b235b489285e4a826d2637a237b89ced19fe873272`
- PMC10006951: `98db9ce440a3d65403059ed94e2c6369b9282b3d144b4c065709c7a31cb79573`
