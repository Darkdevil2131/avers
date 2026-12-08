# Model-enabled claim-screening development check

This checks a real ARES worker, locally pinned CPU model, authenticated report and replay,
and offline export as one pipeline. The source is [the published iPhone step-count
validation study](https://doi.org/10.2196/10418), PMC6329418, whose original NCBI
OAI/JATS archive declares CC BY 4.0. This is a public provided-archive development probe,
not an unseen evaluation, an autonomous discovery test, or patient advice. The three
probe statements are test questions about this study, not new data.

Prepare the model from the public pinned revision, then start the probe. The probe itself
runs with the installed lookup cache offline, uses no API key, and rejects archive/model
identity mismatches.

```sh
export ARES_CLAIM_MODEL_CACHE=/path/to/private/ares-model-cache
python -m scripts.prepare_claim_review
curl --fail --location --max-time 60 \
  'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A6329418' \
  -o /tmp/ares-step-study.xml
python -m scripts.local_screening_development_case \
  --archive /tmp/ares-step-study.xml --output /tmp/ares-local-screen.json
```

## Observed development run

The pinned ONNX graph executed with CPUExecutionProvider. All three queued jobs
recorded completed screening and a total of nine real model comparisons.

| Probe | Automated exported stance | Exact numerical result first / anywhere |
| --- | --- | --- |
| iPhone reported fewer daily steps than the pedometer | Support | No / no |
| iPhone reported more daily steps than the pedometer | Contradiction | No / no |
| Same direction claimed specifically for children | Insufficient | Not a positive evidence target |

The paper reports 9,253 versus 10,530 mean steps per day, in a sample of adults.
The classifier made the expected suggestions on these three authored development
probes, but neither retrieved citation nor the selected findings included the exact numerical
sentence on either directional probe. Scientific assessment remained inconclusive without a reviewer. The
missing quantitative result is an evidence-selection defect, not a reason to
declare the CPU model unavailable or to count the run as independent accuracy.

For release acceptance, do not use this visible paper as a frozen case. Use
independently curated real papers and keep retrieval, model-screen errors, and
reviewer decisions separate. This probe exercises the local *claim-screening*
model, not the optional generative reasoner and not production host capacity.

## Controlled query sensitivity and domain checks

On the combined development branch, all three reports executed the observational
health specialist and separate provenance challenge, checking three candidates
per report. No expert or human scientific assessment was inferred.

A comparison-oriented query variant recovered the exact numeric sentence first
for both directional probes (2/2), without supplying either value or a DOI/PMC
identifier in the query. The children probe still produced an insufficient
stance: the numeric sentence discusses adults. The variant was chosen **after**
inspecting the first development run, and the paper was already provided. No
default serving behavior was changed; this is an observed retrieval sensitivity,
not an independent accuracy improvement.

```sh
python -m scripts.local_screening_development_case   --archive /tmp/ares-step-study.xml --output /tmp/ares-screen-variant.json   --question 'iPhone versus pedometer mean step count steps per day results significant difference'
```

## December 8 integration review

Using the same archived source and pinned CPU model, main and the Webb PR
produced identical citations and missed the reversed comparison when the
exact paired measurement was absent. Supplying either exact source result
sentence directly produced opposition for the reversal and abstention for
the children control. The review candidate uses a neutral results-oriented
local retrieval query only for the explicitly scoped adult, free-living,
cross-sectional device comparison. The author query remains unchanged for
the screen and report, and other populations or qualifiers keep the usual
retrieval path. It does not change the model, human verdict, or external
literature query. The default-query CI probe now requires both exact values
in an adult finding in addition to the expected advisory stance.

This is a single provided-archive test of a known case, not independent
scientific validation or proof of generalized measurement accuracy.
