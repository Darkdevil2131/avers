# Research report evidence selection, 1 December 2026

Each run submitted the SciFact claim text through the API, queued a real worker job in a disposable SQLite database and read the persisted report. The selector ran without model weights or external search. Each cohort shared its own 1,000 abstracts. Annotated documents were included among distractors. The worker never received their identities or rationale labels with the question. The comparison reran the previous selector against the exact passages from each report.

| Measure | Development cohort | Additional training-split cohort |
| --- | ---: | ---: |
| Annotated claims | 50 | 50 |
| At least one annotated paper retrieved | 50 | 50 |
| At least one complete annotated sentence in cited passages | 39 | 43 |
| First selection matched, previous → revised | 12 → 14 | 11 → 24 |
| Any selection matched, previous → revised | 14 → 15 | 16 → 26 |
| Matching / selected sentences, revised | 18 / 146 | 26 / 142 |
| Reports missing all annotated rationales, revised | 35 | 24 |

Selections count when the quoted span and annotated sentence match by containment in the correct document. The comparison baseline is the BM25 selector that admits explicitly reported results. The revision allows descriptive sentences with strong query overlap and uses passage rank to weight the sentence score. Each assessment remained inconclusive, including all eight additional cases without a supplied rationale per cohort. Abstention here follows the product's review policy. These runs do not measure calibrated scientific verdicts, unrestricted discovery, or production inference.

Development claims excluded IDs in the repository's earlier SciFact evaluation records. The additional cohort used the public training partition, excluded studies cited as evidence in the development partition and used seed 20261201. The additional cases were scored after the selection rule was fixed. This is a public-data comparison, not independent expert acceptance. The study pool is restricted, and ties in retrieval can depend on generated database IDs. The archived counts describe the saved runs.

See [case-level results](report-selection-2026-12-01.json). To repeat in a clean environment with requirements.lock installed, run the following from the repository root. Output files must be new. The script verifies the SHA-256 of the public SciFact archive and accepts ARES_SCIFACT_ARCHIVE for offline use.

```sh
PYTHONPATH=. python scripts/evaluate_research_reports.py --split dev --output /tmp/ares-dev.json
PYTHONPATH=. python scripts/evaluate_research_reports.py --split train --output /tmp/ares-train.json
```

## Additional study-disjoint cohort, 2 December 2026

The evidence report workflow ran on 50 additional publicly annotated claims and eight unannotated controls. We excluded prior benchmark claim IDs and studies annotated for those claims. The corpus contained 1,000 abstracts including the annotated papers. The current selector matched the first rationale on 23/50 and at least one rationale on 25/50. On the same passages the earlier v3 selector matched 16/50 and 21/50 respectively. Retrieval found an annotated paper on 48/50 and a complete rationale sentence on 41/50. All 58 assessments remained inconclusive. Independent expert acceptance and calibrated verdicts remain open.

[Case-level outcomes](report-selection-2026-12-02.json). To reproduce the run with the existing evaluation script:

```sh
ARES_LEXICAL_ONLY=1 PYTHONPATH=. python scripts/evaluate_research_reports.py --split train --exclude-previous-cohorts --output /tmp/ares-study-disjoint.json
```

## Experimental supervised rationale ranking

The default worker retains `study-diverse-lexical-v4` from commit `e56dc987`. To enable the candidate on an isolated worker or inline API, set `ARES_FINDING_SELECTOR=scifact-linear-v1` and restart it. To roll back, remove the setting and restart. Each new report records its selection policy and the candidate model's SHA-256. Historical replay uses the policy recorded in the archive and checks the model digest. The candidate uses local scalar weights and ranks exact source sentences using query coverage, title and passage relevance, position, and indicators of reported findings. The scores do not measure scientific truth.

The candidate was trained from 91 separate SciFact training claims, 59 of which supplied both a retrieved positive and a negative example. The fitted model used 1,957 pairwise examples. Its held-out cohort contained 50 additional annotated claims with disjoint annotated studies and eight unannotated controls. The training corpus and 1,000-abstract test corpus share no paper IDs or identical abstract texts. Each tagged claim was submitted to the API and queued worker, with no gold labels supplied to the application. The baseline selectors saw the exact same retrieved passages. This corpus deliberately includes the gold papers. It does not measure unrestricted discovery.

| Outcome on the same 50 annotated cases | First eligible sentences in passage order | Existing worker selector | Experimental selector | Proposed target |
| --- | ---: | ---: | ---: | ---: |
| First finding matches a rationale | 3 | 16 | 23 | At least 43 |
| Any of up to three findings matches | 22 | 18 | 24 | At least 45 |

The retriever found an annotated paper in 46/50 cases for all three selectors. All 58 reports abstained from a scientific verdict. All 638 checked citation and finding spans matched the original texts. Eight unannotated controls cannot establish calibrated abstention. The selector remains experimental. This evaluation does not establish contradiction F1, expert acceptance or inference capacity.

[Case-level results](rationale-ranker-holdout-v1.json). [SciFact](https://aclanthology.org/2020.emnlp-main.609/) was published by Wadden and colleagues. The pinned dataset provides claims and evidence annotations under CC BY 4.0 and S2ORC abstracts under ODC-By 1.0. The repository distributes derived numerical weights and evaluation identifiers. [SciFact license](https://github.com/allenai/scifact/blob/master/LICENSE.md).

Run from the repository root with application dependencies installed. Output must be a new file. Training writes a candidate artifact to the requested destination. Evaluation reads the version bundled with the application. Optionally set `ARES_SCIFACT_ARCHIVE` to the pinned archive for offline operation.

```sh
OPENBLAS_NUM_THREADS=1 PYTHONPATH=. python scripts/benchmark_rationale_ranker.py train --output /tmp/ares-rationale-weights.json
cmp /tmp/ares-rationale-weights.json ares/rationale_weights_v1.json
PYTHONPATH=. python scripts/benchmark_rationale_ranker.py evaluate --output /tmp/ares-rationale-evaluation.json
```

### Published-paper inference workload

The public runner also supports `scripts/inference_soak_check.py --corpus qasper --users 30 --rounds 1 --output /tmp/qasper.json` with the pinned local model. The corpus is the SHA-256-verified QASPER v0.3 test archive. The first eligible reader question for each of 30 distinct NLP papers is submitted as written. Each project contains only its own complete extracted paper within the application's source-size limit. Answer annotations stay with the evaluator. The selection includes only questions with at least one available annotated text paragraph. The output separately records report completion, pinned inference-process returns, rejected proposals, citation integrity, and whether a selected sentence occurred in an annotated paragraph. This is paper-conditioned question answering with SQLite and one worker. It does not test live discovery, scientific correctness of a generated hypothesis, or deployed capacity. Questions and papers come from Dasigi et al. (2021), [QASPER](https://huggingface.co/datasets/allenai/qasper), CC BY 4.0 dataset.

The receipt separates a completed report, a verified return from the
configured local model, and a retained model candidate. A digest alone, a
timeout, or a fallback candidate does not prove a model return. A model
return can still be rejected or abstain; the workload's return check is
not a no-fallback or accuracy check. QASPER relevance is scored at the exact
stored offsets within annotated paragraphs and reports first and any finding
matches. The earlier text-overlap results are not directly comparable. An
eligible candidate that points to the wrong passage is still an evidence
miss even when its quotation is real.

The [December 10 evidence-only baseline](qasper-current-evidence-baseline-2026-12-10.json)
on application revision `9f03a5b` used the current default finding selector
(`scifact-study-v2`) with lexical retrieval. It issued 30 authenticated
requests on distinct QASPER papers within 41 ms. All 30 reports completed
with exact citations; the first finding was in an annotated paragraph for
9/30 questions and any finding matched for 13/30. Citation integrity is
not evidence relevance. The baseline did not invoke the model. The paired
investigate run should use the same cohort, selector and retrieval so
inference results can be separated from retrieval.

The optional evidence critic `ARES_EVIDENCE_CRITIC=outcome-clauses-v1` compares simple English clauses with explicitly named outcomes. It handles leading or trailing exposure clauses, opposing exposure changes, changed outcomes, and ambiguous negation. Different reviewed conditions and conflicting reviewer records are routed to context review. Both Markdown/PDF and the workspace disclose these notes. The default is `lexical-v1`. Remove the setting and restart to roll back. This is a bounded review rule. Performance on expert-labeled contradictions and the proposed macro-F1 gate remain unmeasured.

The first real QASPER run completed all 30 jobs. Eight outputs failed the model's verbatim quotation check. The optional `ARES_PROPOSAL_GROUNDING=sentence-id-v1` protocol gives the local model up to four bounded source sentences per passage and an explicit abstention option. ARES resolves a selected ID to the stored quote and original character offsets. Unknown IDs are rejected. The export discloses who selected and copied the quotation. Replay checks the span in retained and critic-rejected proposals. A valid ID only establishes provenance. The QASPER workload separately measures whether the selected model basis falls within a reader-annotated paragraph. Remove the setting and restart to restore the baseline protocol.

[Claim-to-evidence critic probe](critic-claim-routing-v1.json). On the held-out questions, both critics flagged zero of 12 contradicted claim/paper pairs and zero of 44 supported pairs. As a binary review-routing classifier, each scored macro-F1 0.44 (silence counts as no flag). This probe gives the critic gold rationale sentences. It does not assess contradictions between two independent studies. Reproduce with the ranker benchmark command above, replacing `evaluate` with `critic` and choosing a new output file.

## Span-verified miss attribution

The evaluator now audits each persisted citation and finding against the exact
corpus offsets and checks that a selected span contains a **complete annotated
sentence from that study at the annotated location**. A fragment or the same
text at another location does not count. One complete annotated sentence is
enough for this metric; this does not establish that all rationales supporting
a claim were retrieved. The older substring scores remain separately available
for comparison with the historical archives.

On main `4e9e2f2` using the documented 50-claim public development cohort
(plus eight unannotated controls), SQLite and local LangGraph/lexical retrieval:

| Strict outcome | Annotated cases |
| --- | ---: |
| Complete annotated sentence selected first | 26 |
| Complete annotated sentence selected later | 5 |
| Correct sentence present in a cited passage, not selected | 10 |
| Right study cited, complete annotated sentence outside cited passages | 7 |
| No annotated study cited | 2 |

The old scorer marked 32/50 reports as having a match. The offset-based
audit found 31/50. Case 1042 selected only a fragment even though the old
score counted it. Prioritize sentence selection before changing the whole
retrieval pipeline, then address passage-window misses. Use a separate
untouched expert-reviewed set for launch acceptance; this run cannot
establish scientific accuracy, live discovery, or calibrated abstention.

[Case-level diagnostics](report-span-audit-2026-12-03.json). Reproduce with the
same pinned archive and a new output path:

```sh
ARES_ORCHESTRATION=langgraph ARES_LEXICAL_ONLY=1 PYTHONPATH=. \
  python scripts/evaluate_research_reports.py --split train \
  --exclude-previous-cohorts --output /tmp/ares-span-audit.json
```


## Paired selector comparison on identical worker passages

Use `--compare-existing-selectors` to score the existing offline policies
against the same saved passages and annotate per-case gains and regressions.
The worker does not see the labels. An offline prototype keeps the default
first finding and reserves a remaining slot for the linear selector's top
distinct span. It does not change the serving default or report semantics.

| Policy | First / 50 | Any / 50 | First gains/losses | Any gains/losses |
| --- | ---: | ---: | ---: | ---: |
| Current study-v2 | 26 | 31 | — | — |
| Linear | 27 | 32 | 3/2 | 3/2 |
| Expanded v3 | 23 | 28 | 1/4 | 1/4 |
| QASPER question policy | 17 | 22 | 2/11 | 2/11 |
| Study-v2 plus linear slot (shadow) | 26 | 32 | 0/0 | 2/1 |

The 50 annotated SciFact claims and eight unannotated controls are reused
public development cases. The separate dev-split attempt had **zero eligible
annotated cases** after historical study exclusions, so it supplies no
second validation score. The one-case net gains do not justify changing the
default. The evaluation is lexical, uses a restricted corpus, and does not
establish accuracy or independent confirmation.

```sh
ARES_ORCHESTRATION=langgraph ARES_LEXICAL_ONLY=1 PYTHONPATH=. \
  python scripts/evaluate_research_reports.py --split train \
  --exclude-previous-cohorts --compare-existing-selectors --output /tmp/ares-paired.json
```
