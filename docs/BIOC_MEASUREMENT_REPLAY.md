# Review-only result recovery with the BioC fallback

The verified BioC format marks result paragraphs as `RESULTS` / `paragraph`,
not JATS `body` / `p`. Preserve the same bounded, unique-sentence paired
daily measurement test on this explicitly marked BioC section. A versioned
BioC lead is only valid with its verified BioC citation and matching original
hash and text offsets. Abstracts, methods, tables, multiple candidate sentences,
wrong devices and mismatched cohorts cannot substitute for the scoped result.
The XML path, serving ranker, default-off classifier and XML-only arithmetic
policy are unchanged. The quote remains a lead that needs human verification.

Authenticated development replay with [Amagasa et al., 2019, DOI
10.2196/10418](https://mhealth.jmir.org/2019/1/e10418/) uses [the original NCBI
BioC archive](https://www.ncbi.nlm.nih.gov/research/bionlp/RESTful/pmcoa.cgi/BioC_json/PMC6329418/unicode).
The licensed archive hash is pinned in the replay script. Two opposite
phrasings get the same exact source sentence at characters [5835, 6064);
both were absent before. Wrong device and adolescent-population claims
get no such lead. All four assessments remain inconclusive with the
same ranked findings. This is one exposed adult study, not an independent
accuracy test. Reproduce via the existing API and worker in a temporary project:

```sh
PYTHONPATH=. ARES_LEXICAL_ONLY=1 ARES_CLAIM_REVIEW=off \
  python -m scripts.replay_bioc_measurement /path/to/PMC6329418-bioc.json
```

Pass `--baseline` to the same script when running it from the prior checkout.
