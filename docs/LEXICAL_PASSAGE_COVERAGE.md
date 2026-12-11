# Within-paper passage coverage

This is a development comparison on provided, published QASPER papers.
The authenticated API and queued LangGraph worker receive the question
and the supplied paper, with external discovery and inference off.
The evaluation compares original source offsets to annotations only after
the report returns. These are evidence-location checks, not fresh paper
discovery, scientific correctness, or production acceptance.

## Ten baseline retrieval misses

All ten still reproduced on the pinned model and corpus. Each paper had
an indexed chunk overlapping the annotated paragraph by ≥30 characters.
Seven did not reach either baseline lexical or dense candidate pool;
three reached the cross-encoder but their first matching windows ranked
10th, 11th, and 15th, below the eight-passage budget. None disappeared
at the fusion cutoff or during sentence-boundary expansion.

In an offline diagnostic only, the wider lexical top-16 list contained a
matching window for five of the seven unadmitted cases. Five of the seven
also had a matching window already in the top five of the dense ordering
**before** its similarity threshold. Three cases overlap; the two paths
together cover all seven in this retrospective probe. Those are candidate
pool ceilings, not recovered findings or permission to tune on the ten
misses. Test an adaptive, bounded admission rule on separate development
papers and a newly frozen set before considering it for use.

The [per-case attribution](passage-miss-attribution-2026-12-11.json)
contains one-based matching ranks and pool sizes (never source text).
This is a trace of the ten **known** misses, not a fresh evaluation or an
unmeasured claim that everything else was correct. The other misses on
the original 110 questions include 31 cases with an eligible sentence
already available but not selected as a finding.

The observer is in-process and off by default. It receives only source
IDs and offsets. It is not set from API requests and does not change the
worker's normal passage budget, candidate ordering, replay or exports.

## Separate bounded lexical experiment

In the evaluator only, test one wider lexical lookup on the already
represented source snapshot. It uses the existing project, draft
exclusion and current-source scope. It cannot retrieve from another
source, an abstract, a metadata lead, or an unverified original.
It considers at most 12 non-overlapping extra windows, reranks them and
the current tail with the same local model, and preserves the first six
passages. At most two distinct windows enter; fewer if no suitable extra
is found. It changes neither the eight-passage nor the three-finding
limit, and reuses the incumbent semantic evidence ranker unchanged.

The 30-paper sealed cohort excludes the original fixed 110 and the two
previously evaluated sets of 30 (170 distinct papers in total).
No expected answers, annotated spans, or benchmark case IDs enter
the candidate. No new provider, machine, deployment or spend is needed.

## Reproduce

Use the prepared and pinned local models and dataset in
[the semantic evaluation](SEMANTIC_EVIDENCE.md). Use new output paths.

```sh
python -m scripts.trace_passage_misses /tmp/ares-trace.json
python -m scripts.evaluate_semantic_evidence target /tmp/ares-coverage-target.json --comparison coverage
python -m scripts.evaluate_semantic_evidence other /tmp/ares-coverage-other.json --comparison coverage --workers 2
python -m scripts.evaluate_semantic_evidence coverage-fresh /tmp/ares-coverage-fresh.json --comparison coverage --manifest docs/lexical-coverage-fresh-cohort.json
```

## Result: keep this candidate evaluator-only

| Set | Annotated passage found, before → after | First finding, before → after | Any of three, before → after |
| --- | ---: | ---: | ---: |
| Official development 40 | 34 → 37 | 14 → 13 | 20 → 24 |
| Fixed 30, shared queue | 29 → 30 | 10 → 10 | 20 → 20 |
| Fixed 80, separate projects | 71 → 73 | 22 → 23 | 49 → 50 |
| Newly sealed 30 papers | 25 → 25 | 8 → 7 | 20 → 17 |

The exact original fixed 30/80 case outcomes reproduced before the
experiment. It recovered 3 of the 10 missing passages and two of those
recovered passages yielded matching final findings. Across the fixed sets
there were three added and two lost any-matches. On the newly sealed set,
the pass did not recover a missing passage, and lost three prior exact
matches. Keep the candidate out of serving configuration. The result is
consistent with replacing citation windows changing what the same ranker
can see, even when underlying passage-level recall does not improve.

[Compact paired receipt](lexical-passage-coverage-results-2026-12-11.json)
contains the model/corpus/implementation identities, per-case stages,
gain/loss counts and timings. Worker timings reflect a disposable local
benchmark and are not suitable as a production latency claim. The exact
selected offsets were checked in each run; representative reports also
passed replay. The next targeted experiment should change **candidate
admission only when the original pool is sparse**, test it separately
from changing the final sentence ranker, and preregister new papers.

## Previous ranking experiment for context

The [PR #112 GitHub evaluation](https://github.com/Darkdevil2131/avers/actions/runs/48720128960)
compared the incumbent semantic selector and a joint-context selector with
unchanged retrieval. These are different from the lexical experiment.

| Set | Incumbent: first / any | Joint-context: first / any |
| --- | ---: | ---: |
| Fixed 30 | 10 / 20 | 10 / 19 |
| Fixed 80 | 22 / 49 | 20 / 50 |
| #112 fresh 30 | 11 / 18 | 10 / 18 |
| Official development 40 | 14 / 20 | 14 / 20 |

Note: The report still uses `scifact-study-v2` by default. Neither a
successful workflow nor a citation-location match certifies scientific
truth or authorizes promotion of an experimental selector.
