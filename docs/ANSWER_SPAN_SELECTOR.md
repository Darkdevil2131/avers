# Automatically identify an exact answer-bearing quote

The earlier experimental rerankers had trouble telling a related sentence
from one that contains an answer. This experiment adds an independent,
local extractive question-answering reader over the **same retrieved
passages**. It is evaluation-only and never generates evidence, changes a
verdict, or reaches outside the current citations.

The reader is [deepset TinyRoBERTa SQuAD 2.0](https://huggingface.co/deepset/tinyroberta-squad2)
using the [ONNX Community conversion](https://huggingface.co/onnx-community/tinyroberta-squad2-ONNX/tree/7c9f69b7e6228375169a4553bcfa6639152e3a69),
both licensed CC BY 4.0. We pin the revision and SHA-256/size of the
tokenizer and quantized model, download artifacts only, and run the graph on
CPU with existing NumPy, tokenizers and ONNX Runtime. No credentials, hosted
inference, executable model repository code, or stored model copies in Git.

The first two findings never change. A challenger must be an eligible exact
sentence on the same supplied source, distinct from their paragraphs and
texts. An answer span must lie inside that sentence’s original offsets;
no-answer cases, incomparable or truncated windows, and weak margins
abstain. The final selected quote is the full original sentence, not
rephrased answer text. Reader scores are not probabilities of scientific
correctness; an exact answer span does not prove the claim is true.

We choose the margin using only 40 official development papers. The gate
opens only if it gains a development match with zero previous matches lost.
Otherwise it uses the incumbent unchanged. Separate fixed 30 and 80 plus a
new sealed 26 verify identical citations and first two findings, and
report all gains and losses. The new seal excludes the 110 fixed cases and
nine prior fresh cohorts; 26 eligible distinct papers remained. Shared source/question identities cannot enter
the calibration and held-out runs. Replay checks three known archive cases
as well. Losses across held-out papers block adoption.

The repo’s public evidence benchmark fits no reader weights and does not
prove scientific validity, all-domain readiness, or deployment acceptance.

## Ordering only, with no quote removed

The last-slot candidate did not improve top-three coverage on the fixed 30
or the 26 remaining held-out papers. A separate fallback tests an **answer-first
ordering** without replacing any of the three selected quotes. The reader
checks only those already-selected sentences against the same archived citation
windows. When a calibrated answer margin qualifies, its quote can move up;
all others stay present. The candidate cannot lose a top-three match by
construction, but it can still get the first quote wrong, so first-place gains
and losses are scored, and any first-place loss blocks adoption.

Threshold choice for ordering uses **32 official development papers** that
are distinct from the original 40 calibration cases and all official test
papers/questions. The [ordering workflow](../.github/workflows/answer-order.yml)
runs fixed 30 and 80, the prior 26 as a fixed control, and a separate sealed
28-paper confirmation subset of the official development corpus, never used
for either calibration. It keeps original-archive replay and byte-for-byte
citation/quote membership checks. The first placement result, not a change
to top-three coverage, is the metric of interest. No serving setting changes.

[Extractive coverage audit and optional stricter calibration](EXTRACTIVE_EVIDENCE_COVERAGE.md)
separate a complete exact answer fragment match from a nearby paragraph match.
