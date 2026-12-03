# Experimental quantitative claim suggestions

The draft reviewer can opt into **Include quantitative comparisons (experimental)**.
The default classifier is unchanged. The preview requests `quantitative=true` and
adds search leads only when a sentence has an explicit quantitative comparison
or factor change. This path uses the same offered passages, caps, character
offsets and original digest. It does not queue anything, assign a scientific
verdict, change how reviewers approve revisions, or suggest that a forecast is
a measured result. The experiment suppresses common forecast wording on the
extra route only; it does not repair all false positives of the baseline.

## Development comparison

Run `PYTHONPATH=. python scripts/compare_quantitative_suggestions.py` from the
repository root. It reads the licensed source abstracts from the NCBI BioC
endpoint, records their hashes and reports annotated, offered and suggested
counts. The annotations for the first two papers are inherited from the
[Space recovery case](SPACE_RECOVERY_CASE.md). The CO₂ paper is an additional
known-paper comparison, not a blinded release set.

| Public development abstract | Default precision / recall | Opt-in precision / recall |
| --- | --- | --- |
| [Instrumentation prospects, PMC11550449](https://pmc.ncbi.nlm.nih.gov/articles/PMC11550449/) | 0/2, 0/3 | 2/4, 2/3 |
| [Biosignature interpretation, PMC12501172](https://pmc.ncbi.nlm.nih.gov/articles/PMC12501172/) | 1/2, 1/1 | 1/2, 1/1 |
| [WASP-39b CO₂, PMC9946830](https://pmc.ncbi.nlm.nih.gov/articles/PMC9946830/) | 2/3, 2/4 | 2/3, 2/4 |

Every annotated target appeared among the offered passages in these abstracts.
The new route recovered two quantitative sentences in the source that motivated
the change, but did not recover the qualitative sentence. BioC omitted a formula
in one recovered sentence; treat the suggestion as incomplete and check the
publisher's original. The two comparison papers did not gain or lose suggestions.
Neither the results nor the test fixtures validate scientific accuracy. Keep this
off by default until a larger independently annotated evaluation.
