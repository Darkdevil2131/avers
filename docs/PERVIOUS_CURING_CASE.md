# Pervious concrete: distinguish curing ages in the same specimen

Public development transfer check for the code at the merge of PR #87 (`f0e6672`).
Not an independent or expert-reviewed release score.

**Primary evidence:** [Publisher article and Table 3](https://doi.org/10.3390/ma17143408);
[NCBI PMC11277989](https://pmc.ncbi.nlm.nih.gov/articles/PMC11277989/), CC BY 4.0.
The CC BY archive is downloaded from the official NCBI endpoint and is not committed.

| Probe | What the primary table actually reports |
| --- | --- |
| 30.0 MPa at 28 days, 0.2% fibers, no silica fume or fly ash | Correct: PC_FPP_0.2%, absolute compressive strength, 28-day column. Section 3.2 also reports this result in prose. |
| 31.9 MPa at 28 days, same mix | Wrong curing age: 31.9 belongs to 90 days, not 28. A 30.0 MPa, 28-day citation rebuts that number; the complete correction must also point to the 90-day cell. |
| 28.8 MPa at 90 days, reference mix without fibers | Not established by this paper: 28.8 is the 28-day value and the 90-day cell is marked n.a. Do not transfer the fiber-mix value to its control. |

## Reproduce

From the checkout root with the locked dependencies installed:

```sh
curl --fail --location --max-time 60 \
  'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A11277989' \
  -o /tmp/ares-pervious.xml
python -m scripts.pervious_curing_case --archive /tmp/ares-pervious.xml --output /tmp/ares-pervious-archive.json
python -m scripts.pervious_curing_case --output /tmp/ares-pervious-live.json correct
```

The first run isolates passage selection after ingestion. The second checks discovery in a fresh project with no DOI, PMC ID, or gold numbers in collection queries. It depends on the upstream catalogs and is not a PR CI gate. For a fresh run of each control, omit the trailing case name. The draft is an authored probe about published results, not a second scientific source. The runner checks original-byte preservation, digest of any downloaded target archive, outsider denial, and exact report replay. Lexical evidence-only mode does not measure model inference.

## Observed baseline

Provided-archive mode: the intended full text was loaded and cited for all three probes. Neither of the two evidence-bearing probes selected the explicit 28-day result (first: 0/2, anywhere in findings: 0/2), and the report did not flag the wrong-age value. The 90-day reference control stayed inconclusive. All three replay, original-byte and outsider checks passed.

A separate fresh discovery probe for the correct 28-day claim found the original article and put the exact result inside citation S1; none of the selected findings contained that result. Collection reported partial coverage. The two other cases in this note are archive results, not fresh discovery results.

The evidence metric matches the exact 28-day prose, not a free-standing number or an independently selected table cell. In this baseline, no returned finding cited the relevant Table 3 row either. A table-aware metric must verify study identity, archived representation, sample row, absolute strength unit, age column, and source cell coordinates; it must not count a nearby normalized value or another specimen.

## Follow-up

The archive already preserves the physical Table 3 cells with two header rows and span attributes. The 28-day prose is present in the ingested full text. This is not simply an unavailable-paper failure. Build condition-bound table evidence for exact mix rows and curing-age headers, preserve the original text and source archive, and expose the exact cell path in evidence cards and report replay. Treat the reference mix's missing value as a gap. Do not certify a broader gain until the behavior also works on a different, untouched paper.

## Table-backed follow-up

Run the same archived case with `--expect-table-fix`. This requires the authentic NCBI OAI record; it does not assert live catalog availability. The check recovers the exact 28-day prose only if the formulation table maps the bulk-volume dose to the plain pervious concrete specimen, and the absolute MPa column at that curing age agrees with that prose in the same verified XML archive. It keeps the results table ID, logical row/columns and archive digest with the citation. The evidence card and combined draft PDF display the corresponding table measurements. The archived extraction replay uses the saved citation metadata; it does not independently rerun live collection.

Compared with the recorded 0/2 baseline, the archive run recovered exact evidence first for both evidence-bearing cases. Only the wrong-age case received a correction check (30.0 MPa at 28 days versus 31.9 MPa at 90 days). The no-fiber control remains unresolved. This is a guarded implementation for the matched layout and explicit formulation, not a universal scientific table reader or an independent accuracy result.

## Live collection follow-up

In a draft run for this explicit formulation, when normal discovery has returned a matching licensed BioC full-text record, ARES may make one extra request for the native NCBI OAI XML of the same PMC record. The retrieved prose, not the draft's proposed strength value, gates the extra request. Identity, the matching DOI, archive hash, the open license, exact prose, and the table row/age must all agree before preferring XML. The existing citation limit is unchanged. Failed or unsupported XML does not displace usable BioC text. The collection audit distinguishes unavailable, unmatched, missing and collected table archives.

In an authenticated transport replay using the actual published BioC and OAI files (not live catalogue discovery), the correct and wrong-age claims ranked exact evidence first. The wrong age alone got a citation-backed correction action and the no-fiber 90-day claim remained inconclusive. The report replay, original PDF, source export and outsider denial passed. The provided-archive controls also passed separately.

A separate provided-archive comparison against [PMC10419802](https://doi.org/10.3390/ma16155222), Table 6, checked specimen J4 (21.1 MPa at 28 days; 23.2 MPa at 56 days). ARES cited the correct article, but did not surface the exact table-backed result for this different layout. The current matcher is narrow; this result does not establish transfer across table layouts or scientific acceptance.

Fresh unseeded wrong-age probe on this implementation: public search found the study, the collected BioC representation triggered one NCBI OAI request, and the verified XML was retained. The exact 28-day evidence ranked first and the report noted that 31.9 MPa belongs to 90 days. Original-source download and report replay passed. Collection was still partial: an auxiliary paper failed with an upstream timeout and rate limit. This is a development regression, not a release score.

## Transposed table: ages in rows and mixes in columns

[PMC10419802](https://doi.org/10.3390/ma16155222) uses another layout: Table 4 identifies the formulation and Table 6 keeps specimen J4 in column 6 while changing the curing age by row. ARES now cross-checks the mix ID, recycled-aggregate and polymer-fiber composition, and the absolute MPa header before binding these cells. Its exact prose quotation points at the table; the numeric evidence is the separately labeled original table cell, not a reconstructed quote. On the provided archive, exact cells ranked first for both the correct and wrong-age probes. The 28-day value is 21.1 MPa (row 4), while 23.2 MPa is the 56-day value (row 5). The missing 90-day condition and wrong-mix control did not inherit either result. The two original archives remain separate studies.

Reproduce in a checkout with the locked dependencies:

```sh
curl --fail --location --max-time 60 \
  'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A10419802' \
  -o /tmp/ares-transposed.xml
python -m scripts.transposed_curing_case --archive /tmp/ares-transposed.xml --output /tmp/ares-transposed.json
python -m scripts.transposed_curing_case --output /tmp/ares-transposed-live.json wrong_age
```

The provided-archive runner checks exact values with their cell coordinates, original download, replay, authenticated draft review, and combined PDF generation. No automatic scientific verdict or independent release score is inferred. Results for a fresh catalogue search are a separate metric from this provided-archive replay.

A separate fresh wrong-age run discovered and collected the publisher's Europe PMC JATS without the paper ID or preloaded files. It ranked the exact J4 cell first and issued the age correction. The archive hash, original draft, and report replay verified. Collection still reported a search limit; the remaining controls above were measured with the provided archive.

## Public query anchors

On main `fbb1765`, the latest unseeded retry fell back to PMC with the
full prose query and missed the paper. The scoped curing-table search now
uses three explicit phrases when all appear in the approved public question.
It preserves the existing follow-up search and document limits.

```sh
ARES_LEXICAL_ONLY=1 python -m scripts.pervious_curing_case --output /tmp/pervious-anchors.json wrong_age
python -m pytest -q
```

The updated fresh run found the study as Europe PMC XML, ranked the exact
28-day result first, flagged the wrong-age value for review, and kept the scientific assessment inconclusive. A separate known-ID live
diagnostic on main recovered the official JATS from genuine BioC. That
diagnostic does not exercise unseeded acquisition. Local case artifacts are
under `/workspace/work/jats-case/`. Revert the query patch to restore the
previous search wording. No migration is required.


## Fresh BioC-to-JATS outage probe

On merged main `0ee2d0d`, a fresh wrong-age project recovered the original
JATS after the probe blocked Europe PMC's XML endpoint. The transport
failure was injected. Catalogue discovery, BioC, and NCBI PMC OAI used
live services. The run used lexical evidence selection and no preloaded
paper. The approved query contained no target DOI, PMC ID, or expected
measurements.

```sh
python -m scripts.pervious_curing_case --simulate-xml-outage \
  --output /tmp/pervious-bioc-fallback.json wrong_age
```

The probe requires a successful BioC-to-OAI table upgrade for the target,
a downloadable verified archive, the exact 28-day result ranked first,
and an age-review action. The runner also checks the original draft,
tenant access, report replay, and review PDF generation. Inspect
`collection.table_archive` and the cited `curing_table` in the JSON.
The expected cell is Table 3, row 4, column 3 (30.0 MPa at 28 days).
Column 4 contains 31.9 MPa at 90 days. This is a live development
diagnostic with a simulated outage and depends on the upstream services.

## No-fiber control: discover the study and verify a missing age

For the explicitly scoped no-fiber control the approved public query can use
the same three experiment facets. It does not become a fiber-mix result
request or widen the search budget. If the run cites verified native XML for
the matching formulation and absolute MPa column, the report can point to an
explicitly unavailable control value. It never moves the 28-day value to
90 days, uses another formulation's value, or treats the missing value as
contradiction. Numeric or ambiguous cells do not trigger this message.

```sh
python -m scripts.pervious_curing_case --expect-unreported-control \
  --output /tmp/pervious-control-live.json unmeasured
```

The strict development probe requires an unseeded search with no paper ID or
measured answer in its queries, a verified downloadable original, and the
exact `n.a.` cell for Ref. PC_FPP_0%, Table 3, row 3, column 4. The assessment
must stay inconclusive and the draft and replay must remain unchanged.
An upstream miss is a failed discovery probe, not scientific evidence.

If live collection returns the same study in BioC format without the table,
a matching control identifier can trigger one bounded fetch for its native
NCBI JATS copy. The result is used only if DOI, PMC identity, license, archive
hash and the unavailable control cell verify. Otherwise the BioC copy is
kept as partial evidence. Run the same strict probe with
`--simulate-xml-outage` to exercise this fallback without mocking catalogue
search, BioC or NCBI OAI.
