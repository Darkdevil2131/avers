# WASP-39b mid-infrared recovery case

Before the live run, the evidence target was the MIRI/LRS observation of sulfur dioxide at 7.7 and 8.5 μm in a primary transit of WASP-39b. This is a different measurement and observation from the earlier NIRSpec carbon-dioxide case. The eligible evidence is the exact detection sentence in the abstract of Powell et al., DOI 10.1038/s41586-024-07040-9, or its exact statement of MIRI/LRS detection. The study and available source data are linked at PMC. The case copies only the licensed article text and its permitted archive. Figures require their own reuse check. [Primary paper and source data](https://pmc.ncbi.nlm.nih.gov/articles/PMC10901732/).

The second claim is that the 7.7 μm feature varies between successive primary transits. The detection paper does not establish that comparison. Require two or more comparable MIRI/LRS primary-transit spectra, consistent reduction, and a band-depth difference assessed against the instrumental uncertainty. This case has no preset opposition target. Silence or a failed retrieval remains insufficient evidence.

## Missed-claim regression

Baseline is `8fc7967`, the merge of #63. Its exact WASP-107b PDF passed the browser replay. The third annotation survived PDF extraction, sentence splitting and candidate filtering on page 2 at code-point offsets 228–267. It was the fourth offered excerpt, below the limit of 100, and reached the UI unflagged. The observation-verb rule omitted the copular classification. A bounded classification pattern addresses that failure without matching a named planet or class. Prose, forecasts and quantitative claims outside either pattern can still be missed.

A reviewer can select a page, open **Recover a claim from page text**, highlight an exact 8–600-character span, and add it to the existing queue with optional edited wording and context. The server checks page, offsets, permissions and source text digest and stores the original quote. Review coverage reports selections outside the offered spans separately. Blank and capped pages remain visible. Extracted text cannot establish coverage of unparsed figures.

| Case | Before precision | Before recall | Before misses / extras | After precision | After recall | After misses / extras |
| --- | --- | --- | --- | --- | --- | --- |
| WASP-107b PDF regression | 2/3 | 2/3 | 1 / 1 | 3/4 | 3/3 | 0 / 1 |
| PMC12501172 abstract | 1/2 | 1/1 | 0 / 1 | 1/2 | 1/1 | 0 / 1 |
| PMC11550449 abstract | 0/2 | 0/3 | 3 / 2 | 0/2 | 0/3 | 3 / 2 |

The comparison labels count distinct concrete observational or computed propositions. These are separately labeled public development abstracts inspected after the fix, without PDF rendering or independent expert appraisal. In PMC11550449 all three target sentences survived passage extraction and were missed by suggestion classification. Both comparison cases retain false positives from the existing observation-verb rule. The comparison evaluates suggestions only, with one annotator and no release inference. [PMC12501172](https://pmc.ncbi.nlm.nih.gov/articles/PMC12501172/) [PMC11550449](https://pmc.ncbi.nlm.nih.gov/articles/PMC11550449/)

## Specialist and Critic

The existing worker checks the reported object, measured quantity, instrument, method and conditions in Space passages for recognized exoplanet designations. Explicitly supplied quantity, instrument and method enable priority for exact observation sentences that match the object and all three fields, within the existing shortlist cap. This priority was added after the first MIRI attempt retrieved the correct abstract at citation rank one but the existing ranker proposed a title and other findings instead.

The separate Critic records context mismatches, exact compatible reviewer-entered stance and insufficient evidence. Passages with the same canonical study ID are marked as reused, without assuming that different IDs establish independence. The worker emits the existing real critique completion event. An inconclusive report identifies a specific observation or comparison using the claim's recorded context. These bounded checks do not independently establish a scientific verdict or verify an unstated observing condition. The rank change has not undergone independent evidence-ranking evaluation.

## Reproduction

Use the [disposable stack setup](WHOLE_DRAFT_SPACE_CASE.md#run-on-a-disposable-stack), with no seeded source library. The probe records its required expected paper and passage only for evaluation. It records the supportive review through the existing exact-evidence API and verifies the revised PDF in Chromium.

```sh
PYTHONPATH=. python scripts/compare_draft_suggestions.py
PYTHONPATH=. python scripts/whole_draft_space_case.py --chromium /usr/bin/chromium --output /tmp/wasp107b-replay
PYTHONPATH=. python scripts/whole_draft_space_case.py --miri --chromium /usr/bin/chromium --output /tmp/wasp39b-miri
python -m pytest -q
(cd web && npm test && npm run build)
```

No migration or deployment is required. The previous build remains available for rollback. Scientific release gates and intended-host verification remain open.

## Observed live results

| Attempt | First / any correct citation | First / any correct replacement | False contradictions | Abstentions before review | Failure stage |
| --- | --- | --- | --- | --- | --- |
| MIRI with the generic ranker | 1/1 / 1/1 | 0/1 / 0/1 | 0/2 | 2/2 | Exact detection sentence missed the proposed-replacement shortlist. |
| MIRI with Space observation priority | 1/1 / 1/1 | 1/1 / 1/1 | 0/2 | 2/2 | No substitute for the missing repeat-transit comparison. |

An interim run found the contextual sentence but failed report publication because the new shortlist path skipped the existing finding metadata finalizer. The fixed path uses that finalizer and has a software regression check in both orchestrators.

In the completed Chromium run, the reviewer highlighted the second claim without its final period and queued the original exact span with edited wording. The page counted it outside offered excerpts. Two reviews completed. The Critic flagged the other observation context and marked repeated passages from the MIRI paper as reused. The reviewer supported the detection on an exact passage, while variability stayed inconclusive. Chromium downloaded an approved revised PDF containing the original wording, licensed replacement, and the proposed repeat-transit comparison. The source archive downloaded and the original PDF remained byte-identical. The one positive evidence target was used during development after the initial ranking miss, so the rerun is a regression, not an independent evaluation. Neither this case nor the suggestion comparison estimates contradiction macro-F1.
