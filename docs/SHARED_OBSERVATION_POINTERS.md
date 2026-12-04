# Shared publisher observation pointers

The combined draft review compares explicit publisher-reported MAST pointers
among the citations for **one** claim. Distinct article archives reporting the
same JWST programme and observation are shown together in the workspace, JSON
and combined PDF. Repeated passages from an article or copies with the same
archive hash do not count as two sources. Missing or differing identifiers do
not establish independence. This is a provenance disclosure, not a change to
retrieval, scientific assessment, or approval for revised wording.

## Development replay (known papers)

[PMC9946830](https://pmc.ncbi.nlm.nih.gov/articles/PMC9946830/) and
[PMC9946835](https://pmc.ncbi.nlm.nih.gov/articles/PMC9946835/) both explicitly
report JWST programme 1366, observation 4, in their Data availability sections.
They discuss different NIRSpec modes (PRISM and G395H, respectively). ARES flags
the matching publisher pointers, **not** that the two exposures were identical
or that the papers are independent confirmation. Resolve the instrument mode,
exposure/product identifiers and transit epoch in MAST before using this pair
to support a claim about independent observations.

Fetch the original NCBI PMC OAI XML records for these two known, licensed
articles. No credentials are required. For example:

```sh
for id in 9946830 9946835; do
  curl -fLsS --get 'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/' \
    --data 'verb=GetRecord' --data 'metadataPrefix=pmc' \
    --data-urlencode "identifier=oai:pubmedcentral.nih.gov:$id" -o "$id.xml"
done
ARES_LEXICAL_ONLY=1 ARES_ORCHESTRATION=langgraph PYTHONPATH=. \
  python scripts/wasp39b_shared_pointer_case.py 9946830.xml 9946835.xml
```

On baseline main `2ce5a706`, the combined PDF failed at the data pointer because
the projected citation had no `source_id`. On the updated code the authenticated
SQLite + LangGraph run reviewed one selected excerpt, exposed the warning in
JSON and the downloaded PDF, kept the claim inconclusive, and returned the
original draft unchanged. Archive SHA-256 values for the retrieved XML
(snapshots can vary between fetches):

- PMC9946830: `6ef04b77e22b9cb3da15496ed636b30263a18fb34aeca919f66f818f219e0dca`
- PMC9946835: `8037e874fe49945a7f3a0231f1ce6a4897ccad1506121d41fb73a5c2c0e9fc83`

No dataset was downloaded or classified as independent. The two papers were
preloaded, not discovered by ARES. This is a software replay on genuine
material, not an accuracy benchmark or production validation.

## Approved wording is not scientific approval

The same replay explicitly selects one licensed quotation in the proposed
revised PDF. The inline revision marker keeps the saved assessment visible;
the change record retains the claim-level next action and shared pointer
warning, with both article URLs. Selection changes the wording, not the
evidence assessment. The original PDF stays byte-identical. Stale reports
remain ineligible for new revisions.

The replay also enters a researcher follow-up for that same edited,
inconclusive claim. The note stays separate from quoted evidence and appears
under the corresponding change in the revised PDF. A selected quotation does
not remove the follow-up or turn the claim into a supported result.

## Per-citation Critic disclosure

For a selected claim with a recognized Space subject, the Critic records
whether each cited paper has a matching publisher pointer or unverified
observation independence. Repeated passages from the same study remain
flagged separately. The workspace and combined review PDF show the caveat
alongside the citation and its evidence review. A matching pointer calls for
checking visit, exposure, and instrument in MAST. Differences in programme or
observation numbers alone leave independence unverified.

For a known-corpus comparison, fetch
[PMC9946832](https://pmc.ncbi.nlm.nih.gov/articles/PMC9946832/) by the same OAI
command as the first two papers and pass `--programme-only 9946832.xml` to the
script. Its Data availability statement names programme 1366 without an
observation number. The replay checks both disclosures in the saved review
and combined PDF. The assessment remains inconclusive and the original
draft remains byte-identical.
