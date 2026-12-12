# Reviewing scoped measurements

Keep the default selector in use and automatic direction screening off. For an isolated development comparison set only the selector override `ARES_FINDING_SELECTOR=measurement-study-v1`. Remove it to restore the configured default. The experiment prioritizes daily device pairs and dated instrument observations within a study. It preserves the parent score, study order and tie order. It cannot infer a cohort, filter, exposure, or comparator from a similar paper.

New JATS imports retain abstract and body boundaries. A unique paired daily result in a cited, verified article can appear separately in the report with a source hash and half-open Unicode offsets. This is a lead for review, outside the ranked list and scoring. Legacy imports without section metadata need original inspection. Optional screening withholds direction on detected abstract overlap or mismatched scope. Unknown scope and unresolved differences require human review.
The optional screen recognizes both “mean daily step count” and “mean steps
per day” comparisons. A methods-only description of which devices were worn
cannot supply either direction; the selected sentence must contain the paired
daily measurements. This wording guard does not change the evidence selector.

For an approved original PMC OAI XML file, run
`python -m scripts.audit_jats_cell article.xml request.json`.
The request object requires `pmcid`, `archive_sha256`, exact table `label` and `caption`, literal first-column `row`, ordered `headers` from outer to inner, and `unit`. Check the returned one-based physical XML row and cell, header coordinates, caption, conditions and footnotes against the original. A missing, ambiguous or unreported measurement is inconclusive. This offline check does not validate a PDF layout or feed a verdict.

Quantitative draft suggestions include some negative findings, uncertainty and limitations. Check the packet's page warnings against the uploaded original. OCR, mixed reading order and table structure can still lose claims. Suggestions are editable leads and require independent evidence. Existing revision approval and original preservation rules still apply.

## Body quantity checks

New reviewed-claim reports may include a read-only calculation in the
existing next steps. The source must be an original-verified XML article.
A verified paired body lead can show the signed difference of two daily
means. Selected body findings may show the ascending order of two filter
wavelengths or the observed minus stated strength at an explicit curing
age for one named mixture. The age must bind to the local measurement
clause. No unit conversions, pooling, significance tests or causal
interpretations are performed.

The stored step records the exact quote, half-open Unicode interval,
source ID, citation, text digest and original digest. Replay repeats the
calculation. Ambiguous or unsupported wording can leave no calculation.
Researchers must check the sample, study conditions, controls and
uncertainty. Multiple leads may reflect the same data. This feature
does not change ranked findings, automated stance, approval or scoring.
