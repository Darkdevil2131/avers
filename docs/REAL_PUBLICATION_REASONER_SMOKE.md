# Local reasoner smoke on three original publications

This is a paired development replay on a disposable SQLite database with one
CPU worker and lexical retrieval. Three authenticated research roles queue
the same cases in evidence-only and investigate modes. Their papers are
provided in advance and no live provider is requested. It is not a fresh
discovery benchmark, intended-host acceptance, or independently rated quality.

| Domain | Original | Exact evidence check |
| --- | --- | --- |
| Space | [Eps Ind A Webb observation](https://pmc.ncbi.nlm.nih.gov/articles/PMC11424479/) | 10.65 and 15.50 μm in a cited passage; publisher's GO 2243 archive pointer |
| Technology | [Pervious concrete study, Table 3](https://www.mdpi.com/1996-1944/17/14/3408#materials-17-03408-t003) | 30.0 MPa at 28 days, 31.9 MPa at 90 days, and a warning about the draft's age swap |
| Observational health | [iPhone/pedometer study](https://mhealth.jmir.org/2019/1/e10418/) | Both reported daily means: 9,253 and 10,530 steps |

The runner checks the originals, licenses and exact citations, replays
findings, and checks that the PDF draft has not changed. It records
report completion, queue wait, time to evidence, model status, actual
pinned generation telemetry, and kept model candidates separately.
A completed evidence report is not a completed inference; a completed
inference is not a scientifically reviewed proposal. Rule-based
follow-up candidates do not count as model output.

## December 10 result

The [per-job receipt](real-publication-reasoner-smoke-2026-12-10.json)
was captured on application revision `2031054`. All six jobs completed.
Both modes retrieved the exact target evidence in all three cases, with
unchanged cited spans and inconclusive researcher assessments. The three
investigate jobs all recorded a generation from the pinned Qwen model and
retained one model-generated proposal each for review, without substituting
rule-based candidates.

| Case | Qwen generation | Queue wait | Submit-to-report |
| --- | ---: | ---: | ---: |
| Space | 40.38 s | 0.22 s | 47.94 s |
| Technology | 32.49 s | 47.85 s | 83.42 s |
| Observational health | 30.06 s | 83.30 s | 117.41 s |

The largest reported **model subprocess** RSS was 2,028,856 KiB (about
1.94 GiB), not total host memory. The separate local direction screen
ran one sentence pair for Space and three for observational health. It
ran zero for Technology: the deterministic curing-table warning is not
a directional-model prediction. The three generated proposals were not
graded for scientific validity.

## Reproduce

Install the repository's pinned base and local-reasoner requirements.
Prepare the pinned model and local claim-screen weights with the existing
preparation scripts. Keep both models and the source files local for the test.

```sh
export PYTHONPATH=.
export ARES_CLAIM_MODEL_CACHE="$PWD/state/research-smoke/claim-model"
python scripts/prepare_reasoner.py
python scripts/prepare_claim_review.py
mkdir -p state/research-smoke/originals
for id in 11424479 11277989 6329418; do
  curl -fsSL --max-time 60 \
    "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A$id" \
    -o "state/research-smoke/originals/PMC$id.xml" || exit 1
done
python -m scripts.real_publication_reasoner_smoke \
  state/reasoner/qwen2.5-1.5b-instruct-q4_k_m.gguf \
  state/research-smoke/originals /tmp/ares-new-real-publication-receipt.json
```

The previous [QASPER workload](REPORT_EVALUATION.md#published-paper-inference-workload)
handled 30 concurrent submissions on real NLP papers, with eight outputs
rejected in its original verbatim-quotation configuration. That is distinct
from this three-domain test on licensed original archives and from the
30-user evidence-only software check. Neither run substitutes for a current
30-user full-inference check on the intended host or qualified expert review.
