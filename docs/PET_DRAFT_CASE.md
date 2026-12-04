# Recycled PET concrete draft development case

Baseline commit `e46799c4a8c1360044aee3811661a6173581a02e`. PRs #76 and #77 are merged and their recorded checks passed. This new case uses a purpose-written CC0 note on a real coarse-aggregate replacement experiment. It is outside the frozen release evaluation.

## Criteria recorded before discovery

The annotation covers three distinct claims on two text pages, plus a blank-page check.

| Exact draft assertion | Expected primary evidence |
| --- | --- |
| The concrete experiment reports lower compressive strength as shredded PET replaces more coarse aggregate. | The source's compressive-strength results report the dose trend for the tested mixes. A different PET form, fine aggregate, or curing regime is contextual only. |
| 25% PET: 7.1 MPa. | The experimental results give 7.1 (±1) MPa after 28 days for 25% PET replacement. Review wording must say that this applies to those materials and conditions. |
| The strength data show that the PET mixes remain weaker after 90 days of curing. | A matched control and PET mix tested at 90 days, with comparable coarse aggregate, dosage, curing and method. The target paper reports 7 and 28 days, so it cannot settle this claim. |

A selected control sentence about choosing rows is administrative. It should not count as a scientific claim. Pass for discovery means a complete exact supporting source span, verified against the source text. Related papers, headings, or sentences missing the required mix or time are misses. A rerun with a separately uploaded reviewed copy is a known-corpus diagnostic. It cannot erase discovery misses. Related papers only corroborate when their experiments are demonstrably independent and comparable. A nonsignificant or missing result does not constitute contradiction.

The preselected source for matching is the CC BY 4.0 primary experiment [PMC11547433, DOI 10.3390/ma17215208](https://pmc.ncbi.nlm.nih.gov/articles/PMC11547433/). Its Results section reports the decreasing strength trend followed by the 25% dose result at 7 and 28 days. Only the approved generic discovery questions go into external queries. The benchmark paper identity, expected result text, and draft are withheld from those queries. Other sources must be lawfully ingested and independently checked. Papers without verified reuse permission stay links.

## Baseline and bounded fix

The paired browser runs use the same PDF and public questions, enable the existing experimental quantitative option, and manually recover the unflagged 90-day excerpt in both runs. The default suggestion path stays unchanged. At baseline the exact compact row survived text-layer extraction and sentence segmentation, then failed the prose length/word-count filter. The 90-day excerpt passed extraction, but its bare verb “show” was not flagged by the current suggestion policy. The 90-day claim is still disclosed as a missed suggestion and a manually selected claim.

The change admits a short labelled reading with an explicit pressure, stress, or force unit only under quantitative opt-in. Labels such as planned targets, thresholds and requirements do not qualify. It does not assign a unit to bare numbers, infer material/age context, or automatically queue the reading. The backend checks the exact page span and digest and uses the same permissions and queue limits. Default page coverage counts the recovered/opt-in selections outside default offered passages separately.

| Measure | Baseline discovery | After discovery | After provided-corpus diagnostic |
| --- | ---: | ---: | ---: |
| Correct automated suggestions / annotated claims | 1/3 | 2/3 | 2/3 |
| Suggestion precision | 1/2 | 2/3 | 2/3 |
| Extra suggestions | 1 | 1 | 1 |
| Selected / completed | 2 / 2 | 3 / 3 | 3 / 3 |
| Exact supporting passage retrieved / annotated claims | 0/3 | 0/3 | 1/3 |
| Exact first / any finding among selected positive targets | 0/1 / 0/1 | 0/2 / 0/2 | 1/2 / 1/2 |
| Wrong-paper / wrong-passage findings on selected positives | 2 / 1 | 4 / 2 | 0 / 5 |
| Initial abstentions / selected; false contradictions | 2/2; 0 | 3/3; 0 | 3/3; 0 |
| Independently corroborated claims | 0/3 | 0/3 | 0/3 |

Discovery did locate the target DOI. Baseline cited a CC BY Crossref abstract (source `d33f3726-0af8-403e-9ee8-421dc98e05e7`) and reported three collection errors across the two claims. The after run ingested the target as licensed NCBI BioC full text (source `196abcee-de5c-4e40-956e-4235cea72888`), but its cited spans missed both annotated results. This is a passage-retrieval miss after successful ingestion, not evidence against PET or a provider outage. The new numeric query obtained no additional full text. The worker attempted counterevidence for the direction claim. It recorded no qualifying independent match or contrary result for either positive claim or the 90-day claim. The unrelated and wrong-passage candidates above are counted as retrieval/selection errors, never as adjudicated support or opposition.

The separate diagnostic used the licensed NCBI OAI JATS archive (final diagnostic source `bbdc44bd-e054-4fb4-ba99-2acc3e638a7c`, SHA-256 `a9b5b121c6dc5c6eac9fbeeb8d76b62f021b656519d02f5b45679f84f490c9b9`) and a local query scoped to 25% and 28 days, without giving the answer. The exact measured result ranked first. A human-reviewed relationship was saved through the authenticated evidence API, then Chromium explicitly approved the exact wording and downloaded a separate PDF. Both the upload and the licensed article archive were verified byte-for-byte. No tables or figures were copied. The approved PDF keeps the original wording in its change record. The trend still needs the comparable 28-day dose series, and the 90-day comparison remains open. Discovery did not travel through approval and revised export.

A second openly licensed article reports a measured flexural strength of 1.48 MPa. Its compact CC0 summary was surfaced in opt-in mode; a planned-target negative control with the same value was not. This checks the narrow triage rule on another real source. [PMC10006951, CC BY 4.0](https://pmc.ncbi.nlm.nih.gov/articles/PMC10006951/)

## Reproduction and scope

Use the [disposable-stack setup](WHOLE_DRAFT_SPACE_CASE.md#run-on-a-disposable-stack) with a separate API and LangGraph worker, local SQLite and lexical retrieval. Use a fresh project per run and the same browser script against the baseline and this branch. The script and case document may be copied into a disposable checkout of the baseline for that test. It archives result JSON under the given output directory. Browser approval is attempted only with an exact shortlisted supporting finding. Install Playwright and Chromium as in the existing browser checks.

```sh
ARES_LEXICAL_ONLY=1 PYTHONPATH=. python scripts/pet_draft_case.py --api http://127.0.0.1:3014 --output /tmp/pet-discovery
python -m pytest -q
(cd web && npm test && npm run build)
```

For the separate known-paper case, use a fresh disposable project, the CC BY NCBI OAI record for PMC11547433, and the SQLite database path from that API/worker pair.

```sh
curl -fsSL 'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai:pubmedcentral.nih.gov:11547433' -o /tmp/PMC11547433.xml
ARES_LEXICAL_ONLY=1 PYTHONPATH=. python scripts/pet_draft_case.py --api http://127.0.0.1:3014 --output /tmp/pet-diagnostic \
  --diagnostic-record /tmp/PMC11547433.xml --diagnostic-database /tmp/ares-pet.sqlite
```

The original Development Report and Noesis design were unavailable in the checkout and supplied attachments. The repo's requirements map and user directions informed this work. No model API, purchases, hosting changes or migrations were used. Reverting the patch restores the prior suggestion behavior. This case does not qualify as frozen independent scientific evidence or intended-host verification.

## Dose-and-age passage recovery follow-up

The follow-up starts at `f1d691dbdd5e07efa441aa48052bd50a9292c5d8`. Use the current browser script against both builds. It now includes the known 25% replacement condition in the approved 28-day discovery question, without a title, identifier, or expected result. For this narrowly scoped question, the patch can recover a complete reported MPa result from an already shortlisted, licensed coarse-aggregate full text. It preserves citation offsets, source identity and passage limits. A match is a candidate for separate evidence review.

| Measure | Current main with updated question | Patched live discovery |
| --- | ---: | ---: |
| Correct suggestions / annotated | 2/3 | 2/3 |
| Selected and completed | 3/3 | 3/3 |
| Exact first / any among the two positive targets | 1/2 / 1/2 | 0/2 / 0/2 |
| Wrong-paper / wrong-passage findings on positive targets | 4 / 1 | 3 / 3 |
| Initial abstentions / false contradictions | 3 / 0 | 3 / 0 |
| Approved separate PDF | Yes | No |

Both live runs checked that the original bytes were preserved. The baseline located the CC BY article's full text and completed Chromium approval and export after researcher review. The patched live run had only that article's abstract among the shortlisted citations for the numeric claim. It produced no approved revision. This live pair leaves acquisition and ranking effects confounded. Neither run matched the trend or found comparable 90-day evidence, and both required manual selection of the 90-day claim. The next check for that claim is a 90-day compression test with a matched control under the same mix and curing conditions.

In a controlled recovery check, the original discovery archive from the preceding section already contained BioC full text for the numeric claim. Holding its eight source candidates fixed, the earlier excerpts omitted the result, and the patch surfaced it first, at BioC offsets 20874–21070, with all eight citations retained. A separate known-corpus LangGraph diagnostic using the JATS record also ranked the exact sentence first, and findings replay matched. These checks isolate local recovery and ranking. Live full-text access, cross-domain validation and independent corroboration remain unproved. The tests used local lexical retrieval, Chromium, and no model API.

## Archive lookup and claim coverage follow-up

Baseline `5cec5afa02b0719af0455da6aff0da9407849ba6` includes PR #79. In its paired #79 runs the numeric job never requested PMC11547433 itself. The successful control used the full text acquired by the earlier trend job. In the other project that trend job timed out at Europe PMC and hit an NCBI BioC rate limit. The 90-day job acquired the paper later.

Quantitative opt-in now surfaces the reported comparison with an explicit curing duration. The browser case selects the numeric claim first, assigns each claim its own curing context, and gives a serial batch time to finish. It saves replay bundles and verifies that findings match. The prior workflow selected the previously missed 90-day text manually. Default suggestions are unchanged.

When a consented, draft-linked compression question names a single PET substitution percentage and test age, ARES can promote one compatible Crossref abstract to a full-text attempt. The DOI comes from the live search. Metadata or the official PMC ID Converter maps that DOI to a PMCID. The mapped PMC OAI record is tried first. The worker requires the archive DOI to match and applies the usual source identity and reuse checks before storage. One lookup and one existing document slot cover that path. Counterevidence queries keep the PET, coarse aggregate, concrete and compressive-strength terms. The exact dose and test age are checked locally against the cited result. The worker records provider failures, honors NCBI cooldown, and can retry BioC once only if the wait fits the existing request window.

Run the existing Chromium command above on the updated build. Use the same current script against baseline for a new baseline comparison. The known-corpus command downloads one licensed archive and starts a fresh project with discovery off. The case is development evidence and remains outside the frozen holdout.

| Measure | #79 comparison, prior live control | #79 comparison, prior patched live run | Updated live run | Updated provided corpus |
| --- | ---: | ---: | ---: | ---: |
| Correct suggestions / annotated | 2/3 | 2/3 | 3/3 | 3/3 |
| Extra suggestions | 1 | 1 | 1 | 1 |
| Selected and completed | 3/3 | 3/3 | 3/3 | 3/3 |
| Exact first / any among the two positive targets | 1/2 / 1/2 | 0/2 / 0/2 | 1/2 / 1/2 | 1/2 / 1/2 |
| Wrong-paper / wrong-passage findings on positive targets | 4 / 1 | 3 / 3 | 1 / 4 | 0 / 5 |
| Initial abstentions / false contradictions | 3 / 0 | 3 / 0 | 3 / 0 | 3 / 0 |
| Approved revised PDF | Yes | No | Yes | Yes |

The browser started with an empty project. The numeric job discovered the DOI in Crossref, resolved PMC11547433, and fetched the CC BY archive directly before the trend job ran. Its rank-one candidate was the exact 7.1 (±1) MPa result at extracted offsets 20552–20748. All three findings replays matched. An intermediate attempt still encountered upstream throttling. Provider order and conditions differed across live runs, so these are observations from the case rather than estimates of retrieval reliability.

The trend review found the right article but still missed the annotated directional passage. The 90-day review found no matched comparison and encountered one collection failure. Both stayed inconclusive with their researcher follow-ups in the revised PDF. No independent corroboration was verified. After the browser approval the check initially requested the archive from the wrong run. The rerun cited another version of the article, so the run-scoped endpoint correctly denied that combination. Reopening the saved live project verified the approved PDF, both source snapshots against their respective report manifests, outsider denial and the byte-identical upload. The updated runner checks each archive using its own run. The provided-corpus browser case verifies the same workflow with discovery disabled.
