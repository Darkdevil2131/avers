# Local semantic evidence selection

This candidate uses the same authenticated API, queued LangGraph worker and
source integrity checks. An opt-in selector, `semantic-evidence-context-v1`,
ranks an exact sentence alongside nearby text with a prepared local
cross-encoder. It can surface a sentence whose words differ from the question.
It does not generate observations, assign a truth label, or treat an
unverified original, an abstract, or a catalogue record as evidence. The
selection still has three slots and spreads them across context before
repeating the same context. Every retained citation uses the original offsets.

The selector records a hash of the local model and the selection-policy
version. Replaying an archive checks the selected text and that identity. It
does not repeat retrieval or assess scientific support. The default evidence
selector and deployment setup are unchanged. The new selector requires the
prepared local reranker; a missing model cannot masquerade as a verified
semantic run.

## Full-cohort results

| Development replay | Previous keyword+backfill first / any | Hybrid retrieval with previous selector first / any | Hybrid with contextual selector first / any |
| --- | ---: | ---: | ---: |
| 30 concurrent, same QASPER papers | 9 / 14 | 7 / 12 | **10 / 20** |
| 80 separate QASPER papers | 22 / 35 | 16 / 28 | **22 / 49** |
| 40 separate official development papers | 9 / 15 | 9 / 15 | **14 / 20** |

On the original 30 questions the candidate recovered seven misses and lost
one prior match. On the separate 80 it recovered nineteen and lost five.
The [case-level receipt](semantic-evidence-results-2026-12-10.json) records
all 150 questions, the exact model hashes, and the original-source
regression results. Wider retrieval alone did not improve selection.
The hybrid runs cited at least 30 characters of an annotated paragraph
for 29/30 and 71/80 questions. The selector's remaining misses therefore
include 9 and 22 cases where annotated context was already cited. That
does not prove the retrieved portion was enough to answer the question.

All runs are evidence-only; this is not a test of generative Qwen reasoning
or a public deployment. Three known original-paper draft regressions
(Webb observation, concrete curing and adult step counts) kept their
expected citations, original source bytes, and inconclusive verdict in
the new profile. These regressions do not serve as independent evaluation.
Keep the option off by default because there are case-level regressions
and no expert release acceptance.

## Reproduce

Use the project's pinned dependencies, then prepare the existing
`all-MiniLM-L6-v2` embedding and `ms-marco-MiniLM-L-6-v2` reranker snapshots.
Use a writable cache and no API key. Once prepared, the evaluation runs offline
against the pinned official [QASPER release](https://aclanthology.org/2021.naacl-main.365/).

```sh
export PYTHONPATH=. ARES_MODEL_CACHE="$PWD/state/models"
export HF_HOME="$PWD/state/hf" HF_HUB_DISABLE_XET=1
python scripts/prepare_models.py
export HF_HUB_OFFLINE=1
python -m scripts.evaluate_semantic_evidence target /tmp/ares-semantic-target.json
python -m scripts.evaluate_semantic_evidence other /tmp/ares-semantic-other.json --workers 3
```

The optional partitioning leaves the 30-user shared database intact.
The target uses the 30 concurrent authenticated submissions in a shared
disposable SQLite database; the other 80 use separate disposable projects.
Each query uses one provided NLP paper. Comparison includes the preceding
anchored keyword selector, the previous selector with hybrid retrieval, and
hybrid retrieval with the semantic selector. The labels are only scored after
the report is returned, never supplied to retrieval or selection. A match
requires an exact selected span within a reader-annotated paragraph. It is
not an answer score, independent scientific validation, live discovery, or
evidence of capacity on a production host.
