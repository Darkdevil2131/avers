# Claim-linked evidence screening

Use **Evidence review → Record claim → Research this claim**. A worker with the optional local model screens the final retrieved evidence against that claim. The results appear beside the reviewed assessment and in the exported report. The assessment continues to use eligible reviewer-entered evidence. A question submitted without a linked claim uses the ordinary research workflow.

## Configuration

On an existing CPU worker with sufficient memory and disk, run `PYTHONPATH=. python scripts/prepare_claim_review.py` once with the locked application dependencies. For an existing Compose installation, `docker compose run --rm --no-deps -e PYTHONPATH=. worker python scripts/prepare_claim_review.py` uses the shared model volume. The script retrieves a fixed public tokenizer and quantized ONNX graph. No API key is needed. Enable `ARES_CLAIM_REVIEW=deberta-nli-v1` on the worker and restart it. Set it to `off` to roll back. The inference path only reads local artifacts.

The worker ranks at most twelve candidate sentences from the run's audited passages. It passes each exact source sentence as the premise and the selected claim as the hypothesis. The model's strongest directional score and the existing retrieval rank determine review order. The screen shows at most three spans, reserving a place for another study when available. An unresolved signal includes neutral predictions and predictions below 0.70. The threshold is a review policy. It has no clinical or scientific confidence interpretation. Oversize inputs are skipped whole. Missing artifacts, inference failures and exhausted run budgets produce explicit statuses. The feature requires additional RAM and has not been qualified on a free production instance.

The [upstream model](https://huggingface.co/cross-encoder/nli-deberta-v3-small/tree/80dd65bdcda723aee9ed855dc1c3082d8b3e6842) is Apache-2.0 and trained for general textual inference. Source wording, numerical context, study design and causal interpretations still require human review.

## Evaluation

Run `PYTHONPATH=. HF_HUB_OFFLINE=1 python scripts/evaluate_claim_review.py` after preparation. Use `ARES_SCIFACT_ARCHIVE` to supply the pinned dataset offline. The evaluator uses real claim creation, run submission, worker execution, report retrieval, and archival replay. Public labels stay in the scorer. For each cohort it prints the corpus digest, claim IDs, retrieved-paper and rationale matches, verified screening spans and stance confusion counts.

The reference cohort includes 50 annotated claims and eight unannotated controls. A second cohort uses distinct published studies outside the fitted ranker's training corpus and previously labeled studies. Some studies may have appeared as retrieval distractors. This provides an additional public evaluation, and does not establish independence from upstream model pretraining. Controls without annotated evidence do not establish verified negatives.

Stance is scored twice. The controlled test supplies the annotated rationale sentences from the correct paper. The end-to-end test requires a matching source span from the actual report. Each uses one label per unambiguous claim–paper pair. Missing or unresolved predictions count as false negatives for the true class. Wrong directional predictions also count as false positives for the predicted class. Macro-F1 averages the two class F1 values. This measures claim–evidence review routing. Scientific disagreement between independent studies requires a separate evaluation.

## Measured event rates

In **Calculations → Event proportion and uncertainty**, enter the observed event count and number of independent binary observations. The authorized project endpoint `POST /projects/{project_id}/tools/binomial_interval` records the input and output in the project audit. The result includes the observed fraction and two-sided 95% Wilson interval. Study-level dependency, selection bias and causal effects require a different analysis. [NIST method reference](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm)
