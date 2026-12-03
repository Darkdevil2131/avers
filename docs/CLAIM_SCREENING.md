# Claim-linked evidence screening

Use **Evidence review → Record claim → Research this claim**. A worker with the optional local model screens the final retrieved evidence against that claim. The results appear beside the reviewed assessment and in the exported report. The assessment continues to use eligible reviewer-entered evidence. A question submitted without a linked claim uses the ordinary research workflow.

## Configuration

On an existing CPU worker with sufficient memory and disk, run `PYTHONPATH=. python scripts/prepare_claim_review.py` once with the locked application dependencies. For an existing Compose installation, `docker compose run --rm --no-deps -e PYTHONPATH=. worker python scripts/prepare_claim_review.py` uses the shared model volume. The script retrieves a fixed public tokenizer and quantized ONNX graph. No API key is needed. Enable `ARES_CLAIM_REVIEW=deberta-nli-v1` on the worker and restart it. Set it to `off` to roll back. The inference path only reads local artifacts.

The worker uses the order of the three review sentences selected by the selected learned rationale ranker (the linear version when the ordinary selector is active). A stance score cannot move a sentence up the list. Before inference, the sentence must share at least two distinct normalized content terms with the claim and cover at least half the claim terms. This conservative prerequisite can miss paraphrases. A qualifying source sentence is the premise and the recorded claim is the hypothesis. An unresolved signal includes neutral predictions and predictions below 0.70. The threshold is a review policy. It has no clinical or scientific confidence interpretation. Oversize inputs are skipped whole. Missing artifacts, inference failures and exhausted run budgets produce explicit statuses. The feature requires additional RAM and has not been qualified on a free production instance.

The [upstream model](https://huggingface.co/cross-encoder/nli-deberta-v3-small/tree/80dd65bdcda723aee9ed855dc1c3082d8b3e6842) is Apache-2.0 and trained for general textual inference. Source wording, numerical context, study design and causal interpretations still require human review.

## Evaluation

Run `PYTHONPATH=. HF_HUB_OFFLINE=1 python scripts/evaluate_claim_review.py` after preparation. Use `ARES_SCIFACT_ARCHIVE` to supply the pinned dataset offline. The evaluator uses real claim creation, run submission, worker execution, report retrieval, and archival replay. Public labels stay in the scorer. For each cohort it prints the corpus digest, claim IDs, retrieved-paper and rationale matches, verified screening spans and stance confusion counts.

The reference cohort includes 50 annotated claims and eight unannotated controls. A second cohort uses distinct published studies outside the fitted ranker's training corpus and previously labeled studies. Some studies may have appeared as retrieval distractors. This provides an additional public evaluation, and does not establish independence from upstream model pretraining. Controls without annotated evidence do not establish verified negatives.

Stance is scored twice. The controlled test supplies the annotated rationale sentences from the correct paper. The end-to-end test requires a matching source span from the actual report. Each uses one label per unambiguous claim–paper pair. Missing or unresolved predictions count as false negatives for the true class. Wrong directional predictions also count as false positives for the predicted class. Macro-F1 averages the two class F1 values. This measures claim–evidence review routing. Scientific disagreement between independent studies requires a separate evaluation.

## Measured event rates

In **Calculations → Event proportion and uncertainty**, enter the observed event count and number of independent binary observations. The authorized project endpoint `POST /projects/{project_id}/tools/binomial_interval` records the input and output in the project audit. The result includes the observed fraction and two-sided 95% Wilson interval. Study-level dependency, selection bias and causal effects require a different analysis. [NIST method reference](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm)

The optional [within-study evidence selector](STUDY_RANKING.md) also supplies the claim-screening candidates. Its policy is recorded as `claim_screen.selector`.

## Rejected bounded-context experiment

The evaluation-only `deberta-context-v2` policy gives the model the selected sentence together with its immediately preceding and following sentences from the same audited passage. It expands only when the complete context fits 1,600 characters. The existing 384-token input limit still applies to the complete premise–claim pair. Oversize input produces an unresolved result. Setting `ARES_CLAIM_REVIEW=deberta-context-v2` in a deployed application is rejected. The evaluation script injects it into a disposable application solely to reproduce the comparison.

The report stores the exact context text and offsets alongside the selected evidence sentence. The review panel and document exports show that context. Offline replay rejects altered, missing or out-of-passage context. The policy retains the chosen evidence order and leaves scientific assessment to recorded human reviews.

The real-publication workflow compares this policy with `deberta-nli-v1` on the same fixed cohorts, sequentially on one runner. Both policies use the same model and evidence selector. The selected sentence must independently pass the topic check; surrounding context cannot make a weakly related selection eligible. The gold-rationale diagnostic remains common to both, while end-to-end stance counts reflect the actual pipeline.

On 3 December, the controlled comparison reduced reference-cohort stance macro-F1 from **0.3075 to 0.2596** and increased false opposition suggestions from **1 to 2**. The smaller additional cohort increased from **0.1176 to 0.1667**. One of eight unannotated controls received a directional suggestion under context review, versus none under v1; these controls are not established scientific negatives. This mixed outcome does not justify deploying the context policy. The default remains screening off, with v1 available only as human-review assistance. See [the recorded comparison](claim-context-comparison.json) and [public run](https://github.com/Darkdevil2131/avers/actions/runs/47030777575).

Each comparison publishes a `claim-review-comparison` artifact for seven days. It contains both policies' commit and model identities, cohort summaries, selected source spans, model context, abstention reasons and annotated/predicted stance pairs for every case. Download it from the workflow run to inspect missed evidence or false contradictions. These development cohorts have already been inspected; they are not a new unseen acceptance set. A successful workflow means the evaluation completed, not that the scientific accuracy targets passed.
