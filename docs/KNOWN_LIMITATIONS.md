# Known limitations

The product is not complete or ready to claim scientific reliability.

- The coordinator makes bounded policy decisions from existing passages and search-result counts. It is not a generally intelligent autonomous research team.
- Hybrid retrieval and reranking use real pretrained models, but evaluation is limited to a restricted SciFact development subset, with no independent final acceptance. Dense retrieval currently scans at most 10000 active project passages; beyond that it visibly uses lexical retrieval. This is a bounded single-host implementation.
- Full-text ingestion supports explicitly recognized CC BY/CC BY-SA/CC0 JATS documents through approved literature archives. Researcher-uploaded PDFs support bounded text extraction and OCR; automatic web collection does not scrape arbitrary PDFs. There is no unrestricted crawler, automatic retraction registry, or broad cross-disciplinary source coverage.
- Claim candidates use sentence reranking when models are available, with a pattern fallback. Restricted SciFact rationale precision is only 33.3%; no automatic causal/context verification exists. Normalized manual context comparisons do not understand synonyms or unit equivalence.
- Local Qwen inference is real but small and fallible. A test produced an unsupported mechanism; the narrative was rejected by the revised report policy. Exact quotes establish provenance only. Generated mechanisms and falsification proposals remain unvalidated and may be wrong.
- Scientific report assessments still abstain. The system does not establish fraud, fabrication, novelty, scientific proof, or safety of an experiment.
- Each response creates pending memory. Approved memory is available for review; owner relevance feedback can adjust dense retrieval for similar questions. No automatic training on self-generated text or model-weight learning occurs.
- SQLite authorization is application-enforced. The PostgreSQL backend adds database RLS and separate runtime roles, tested with concurrent tenant reads. Source budgets are 1000 snapshots/20 million characters per project. Bounded per-process ingress admission and upload deadlines exist; distributed abuse prevention and production multi-instance isolation remain incomplete.
- Optional model files require preparation on the host. No automatic model download happens during requests; missing models are disclosed. The host must have sufficient CPU/RAM/storage. These resources are not guaranteed to be available indefinitely free.
- Container build and startup pass CI. No public production deployment, visual browser/WebGL acceptance, sustained production/inference load certification, or scientific expert validation has been completed.

A short 30-user HTTP workload passes with PostgreSQL and SQLite. It covers source isolation and queued writes, not model inference or sustained production operation. See LOAD_VALIDATION.md.

The November 12 selection revision improves first-choice matches in small paired samples but loses aggregate candidate precision on distinct claims. Exact results and live/Compose workflow boundaries are in IMPROVEMENTS_2026_11_12.md. These checks do not turn the system into a scientifically validated autonomous researcher.

### Draft review regression scope

The batch and single-claim development replays use the same verified original
[adult step-count comparison](https://mhealth.jmir.org/2019/1/e10418/).
With a matching fingerprint, the batch replay recovers the exact daily means
for both devices and flags two reversals of their direction as advisory only.
The child comparison keeps any retrieved adult evidence visible but requires
a separate population review; it is not scored as a model prediction. These
are provided-archive regressions, not a discovery benchmark or independent
scientific validation.

Retried draft reviews keep their saved claim, original upload, and past run,
and queue a new run with the original research settings. Repeated submission
of the same retry does not create another run.
