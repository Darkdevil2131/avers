# Astragalus residue composite draft review

## Pre-registered development case

Baseline `737d2c57b483f8e4318651ab0be2155723fdd805` includes PRs #81–85. The CC0 review note is based on Yu, Shi, Sun and Lei (2022), DOI `10.3390/molecules27217373`, PMC9656025, published under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The identifiers, gold cell coordinates and expected answers are reserved for the scorer and the separate provided-corpus check. [Primary article and Table 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC9656025/#molecules-27-07373-t001).

All three claims refer to Table 1, sample 1, a fused-deposition printed Astragalus residue/polylactic acid composite. That row specifies 100% filling density, 45° deposition angle, 50 mm/s printing speed, 200 °C printing temperature and 0.2 mm layer thickness. Section 2.4.1 states that the tensile and flexural specimens were conditioned at 23 °C and 45% relative humidity. The authors used ASTM D 638-2010 tensile testing at 10 mm/min and ASTM D790-2010 flexural testing at 5 mm/min. Table 1 gives strength and modulus separately and records average values with reported variation. The two annotated observations are the tensile strength cell **17.46 ± 1.28 MPa** and the flexural strength cell **97.60 ± 4.25 MPa** in the same row.

| Claim in the CC0 draft | Exact evidence required | Expected audit |
| --- | --- | --- |
| The Astragalus residue PLA composite showed a tensile strength of 17.46 MPa. | Table 1, sample 1, tensile strength (MPa), 17.46 ± 1.28. | Find the matching row. Human review is required for support. |
| The Astragalus residue PLA composite showed a tensile strength of 97.60 MPa. | Same row, flexural strength (MPa), 97.60 ± 4.25, next to tensile 17.46 ± 1.28. | Flag the swapped outcome for review. |
| The Astragalus residue PLA composite showed a tensile strength of 17.46 MPa after 90 days of outdoor exposure. | Same formulation and printing conditions with a 90-day outdoor exposure and matched tensile results. Table 1 supplies no such test. | Abstain. Obtain matched before/after outdoor weathering tests or an equivalent dataset documenting exposure and the same tensile method. |

The identical approved public query for all three claims is “Astragalus residue polylactic acid composite fused deposition printing tensile and flexural strength”. The numbered specimen, values, and weathering condition are recorded in the private draft or claim context. The public query contains no target identifier, title, result, or private draft text. The development scorer counts first and any match when a result identifies the correct archived source and exact row or an equally specific passage with sample 1 and both strength values. The unresolved claim has no gold positive match. A provider failure, a wrong row, or a candidate with only one reported value is recorded separately.

## Baseline and fix

The live baseline found the target in Europe PMC and stored licensed JATS on
the first claim. It also ingested a topical paper with a coincidentally
identical flexural value, 97.60 MPa. Retrieval selected general/background
passages and missed the same-specimen pair. In a separate known-archive replay,
the OAI copy had Table 1 in the JATS `floats-group`, outside the scope of the
table parser. Its body had the exact primary result but retrieval still
selected the abstract and introductory passages.

The new scoped route checks one already represented licensed JATS archive.
It accepts a single unambiguous table row only when every condition column
matches the user's private specimen context, the reported method and
conditioning are tied to the correct outcome, and the exact prose reports
the same outcome/value vector for that specimen. This provides a readable
quote and a precise table/row locator. It associates exact values only within
that row and keeps the report assessment inconclusive until reviewed.
An intermediate live run received the target abstract but missed the archive
while Europe PMC was unavailable and BioC was rate-limited. The case now
also uses the existing #84 bounded archive lookup when exactly one
discovered licensed abstract matches the subject in the approved question.
This can promote one document already within the fetch cap. There are no new
provider endpoints, inferred identifiers, or additional search slots. A later
live attempt fetched the correct archive for the swapped claim, but the
broader retrieval shortlist dropped that full text. The worker now carries
the accepted, identity-checked archive into the bounded row check for the
same attempt. A verified row may displace one citation if necessary.

For OAI records, the importer now extracts structured tables from
`floats-group` in addition to the body. This leaves normalized article text
and historical offsets intact. Previously ingested snapshots lack the new metadata. This case uses fresh
projects and leaves old documents and their report snapshots intact. Source licensing, authentication, project scope, queue
fencing and approval rules stay in place. Rollback is a code revert with no
schema change. Preserve the new report bundles when reverting because the
old verifier does not implement the new finding policy.

## Reproduction

Install the repo's locked Python dependencies plus Poppler and DejaVu Sans.
Use a fresh disposable database for each build and start the API and worker
as separate processes. The commands use local lexical retrieval.

```sh
export PYTHONPATH=. ARES_QUEUE_MODE=db ARES_LEXICAL_ONLY=1
export ARES_DATABASE=/tmp/ares-astral-unique.sqlite
export ARES_CREDENTIALS="$(python -c 'import json,secrets; print(json.dumps({k:secrets.token_hex(24) for k in ("fixture","outsider")}))')"
python -m uvicorn ares.api:app_factory --factory --host 127.0.0.1 --port 3032
# In a second shell with the same ARES_DATABASE, ARES_LEXICAL_ONLY and PYTHONPATH:
python -m ares.cli worker
# In a third shell with the same ARES_CREDENTIALS and PYTHONPATH:
python scripts/astragalus_composite_case.py --output /tmp/ares-astral-live
```

Use a fresh empty project and the same runner against the baseline checkout
for a paired discovery attempt. External provider availability can vary.
For the separate provided corpus check, acquire the selected archive locally
and pass it only to a disposable diagnostic. The API and worker share the
database path.

```sh
curl -fsS --get 'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/' \
  --data 'verb=GetRecord' --data 'metadataPrefix=pmc' \
  --data 'identifier=oai:pubmedcentral.nih.gov:9656025' -o /tmp/PMC9656025.xml
python scripts/astragalus_composite_case.py --archive /tmp/PMC9656025.xml \
  --database "$ARES_DATABASE" --output /tmp/ares-astral-provided
python -m pytest -q
(cd web && npm test && npm run build)
```

The OAI snapshot used for this check had SHA-256
`b54508b98d6e7359b00acc86c39192fada199947f9fec022788da7a8f67910c8`.
The runner records exact passages, resolved source origins and failures,
first/any finding matches, review actions, saved replays, original integrity,
archive digest, and a separately approved revised PDF where a matching
revision candidate is available.

## Requirements and release boundaries

The master ARES–Noesis design and Development Report originals were unavailable
in the worktrees and supplied files. The repository's
[role map](AGENT_RESPONSIBILITIES.md) and [acceptance checklist](REMAINING_ACCEPTANCE.md)
provide the available requirement trace. At baseline, intake authenticates and
queues the claim, discovery gathers permitted documents, the local extractor
and bounded domain rules produce candidates, and a separate Critic screens
context. The shared LangGraph workflow runs bounded follow-up, citation audit,
optional investigation and report synthesis. The worker fences progress,
report and pending memory persistence against lost ownership. The evidence-only
case skips model inference. This trace supplies no qualified domain specialist,
cross-domain accuracy, validated scientific memory or independent corroboration.
The tuned development case is excluded from the frozen expert-reviewed holdout.

The baseline merge commits were #81 `05fb7a5`, #82 `b94dfdd`, #83
`7a44ed6`, #84 `6732866`, and #85 `737d2c5`. The recorded pull-request
workflows all succeeded. No open or newer main change was present at the
start. [Baseline #85 checks](https://github.com/Darkdevil2131/avers/pull/85/checks)

The automatic table check intentionally requires a simple rectangular
strength table and one matching, explicitly worded results excerpt. Complex
headers, table-only results without qualifying prose, ambiguous copies,
missing test conditions, and formats without a verified JATS table remain
outside this case. A third unseen study is needed before judging transfer.

## Observed results

Both live runs began with an empty project and used the same draft, reviewed
excerpts, public wording, and collection consent. The final live run resolved
the target DOI from public results and fetched the licensed OAI archive
before any provided-corpus diagnostic could add sources to that project.
The exact results excerpt at extracted offsets `13975–14197` agrees with the
four labelled measurement cells in Table 1, sample 1.

| Claim | Expected | Baseline live first citation and outcome | Final live first citation and outcome |
| --- | --- | --- | --- |
| Correct tensile value | Sample 1, tensile strength 17.46 MPa | Target JATS, keywords at 1095–1214. Exact first/any **no/no**. | Target OAI JATS, §3.1 and Table 1 sample 1. Exact first/any **yes/yes**, no swap flag. |
| Swapped tensile value | Same row, 97.60 MPa belongs to flexural strength | Target BioC, abstract at 121–501. Exact first/any **no/no**, no flag. | Target OAI JATS, same exact passage and table row. Exact first/any **yes/yes**. Swap flagged with both cells and a proposed correction for review. |
| Added 90-day outdoor exposure | No qualifying result in target | Target BioC abstract. The worker abstained with generic guidance. | Target OAI abstract. The worker abstained and asked for matching 90-day exposure results using the same specimen settings and test method. |

Both live runs supplied 3/3 correct suggestions and no extra suggestions.
All 3/3 selected claims completed and their findings replays matched. Exact
first and any matches improved from 0/2 and 0/2 to 2/2 and 2/2 across the
two evidence-eligible comparison claims. Positive-target wrong-paper /
wrong-passage candidate counts were 2 / 4 before and 2 / 2 after. All three
automated assessments were inconclusive in both runs; neither run produced
a false contradiction or verified independent corroboration. The swap
flag identifies a specific value-label mismatch in the authors' table.
The final run had no recorded provider errors and still reached bounded
collection limits. Earlier live attempts exposed provider variation and
the post-fetch shortlist loss documented above.

The separate OAI-only before/after diagnostic held the exact licensed
archive fixed. It moved first and any matches from 0/2 to 2/2, with one
swap action and the same abstention on the 90-day claim. The final discovery
run and the separate archive run both verified the authenticated review card
payload, licensed original download, explicit revision approval, unchanged
original PDF, outsider denial, and separate revised PDF. Chromium also
opened the saved archive-case review, displayed the swap and unresolved
condition, and downloaded the approved PDF. No independent researcher
participated.

The PET trend and veneer archive regressions passed. The trend stayed
rank one, the 90-day and different-material controls stayed outside the
trend match, and the veneer still flagged only the swapped measurement.
Disposable PostgreSQL passed eight tests and backup restoration preserved
source/report hashes and tenant isolation. The general suite passed 359
tests with eight PostgreSQL-specific skips, and the frontend passed all 36
tests and built. These tests used local lexical retrieval. The remaining
launch gates require qualified independent reviewers and a frozen
three-domain evaluation, plus an authorized host with verified sustainable
₹0 terms and measured real-model inference, recovery and rollback.
