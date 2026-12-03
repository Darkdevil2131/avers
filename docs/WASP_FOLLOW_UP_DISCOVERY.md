# WASP draft follow-up discovery

The first five words from a public research question are not necessarily the
search target. For a question naming exactly one WASP planet and one recognized
atmospheric quantity, CO2, ARES uses catalogue spelling variants and the
recognized CO2 names in the second, adaptive search. Other quantities retain
their old behavior; the candidate SO2 query timed out twice and was not enabled. The
initial provider query, search and download budgets, and other follow-up
routes are unchanged. The follow-up uses the authorized question only: the
original uploaded wording and the optional context fields are not added.
Without external-search consent, neither provider is called.

## Development retrieval probe

Use the free Europe PMC metadata endpoint through a reproducible probe. This
does not download papers, identify verified contradictions or change a verdict.

```sh
PYTHONPATH=. python scripts/evaluate_wasp_follow_up.py --output /tmp/ares-co2-probe
```

The explicit metric is the number of top-eight bibliographic titles naming
WASP-39b or WASP-39 b, not the number of studies establishing or disputing a
claim. In a CO2 development probe, one title out of eight matched on the
baseline and five out of eight with the anchored query. The new results
included [time-resolved terminator analysis](https://doi.org/10.1038/s41586-024-07768-4)
and [NIRCam observations](https://doi.org/10.1038/s41586-022-05590-4).
The baseline also returned the original CO2 detection paper, whose title does
not name the planet; that paper does not count on this metric. The anchored
query is therefore a comparative follow-up and does not replace primary search.
The five titles do not establish five independent observations, and the
original CO2 detection paper was absent from the anchored top eight.

CO2 JSON response SHA-256 in the observed run:
- Baseline: `5d628deaa8e657738abcaa4ce915622b6189b5485df4cea63a6267098df0b189`
- Anchored: `94dcebafab7e00559505f7a8fdcd0fc44dc391e5ea49e975598157c91896a1b4`

Provider ordering can vary. The probe reports a timeout or rejected response
separately, never as a zero match. Neither this probe nor the software-only
consent/budget regression is a frozen scientific acceptance result.
