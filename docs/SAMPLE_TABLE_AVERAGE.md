# Exact lookup for an explicit sample's average

This release-development case uses the original CC BY study
[Jasińska et al., Table 3](https://pmc.ncbi.nlm.nih.gov/articles/PMC8510005/#materials-14-05678-t003).
For 1P30, the average is 0.249 W/(m·K), while the two individual readings are
0.244 and 0.254. The row label and average span the two readings. The locator
uses one-based native table rows and columns including headers: row 10,
column 3. ARES does not calculate a new average, transfer a different
sample's value, or use the table as an automatic claim verdict.

The worker checks only an explicit single sample and average conductivity
request, against existing verified native XML citations from the run. It
reparses the checksum-verified original, refuses mismatched units and
ambiguous coordinates, and gives a direct table link. Missing, ambiguous
or unsupported layouts get a next step without a value. This does not
increase the collector's search budget and is not a generic table parser
or a test of scientific accuracy across domains.

Controlled authenticated replay (requires the normal PDF system tools):

```sh
curl -fL 'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A8510005' -o sand-lime.xml
PYTHONPATH=. python -m scripts.sample_table_development_case --archive sand-lime.xml --output controlled.json
PYTHONPATH=. python -m scripts.sample_table_development_case --output live.json
```

Omitting the archive starts a fresh project and puts no paper ID or answer
in each external query. The live report records an exact cell match or a
miss separately. It still checks inconclusive assessment and unchanged
draft bytes. A result from one published paper is not independent acceptance.

When the draft asks for a control comparison, the worker additionally
requires the paper's explicit designation of the control, a single
paragraph describing the shared test method, and a second cell in the
same original table and average column. The known case pairs row 10
(1P30, 0.249) with row 2 (WP, 0.528). The saved pointers contain the
exact offsets of the control designation and shared method in the
normalized text of the checksum-verified original. The report gives
the direction only for those specimens in that experiment, and can
flag clearly reversed draft wording without assigning an automatic
verdict. Add `--reversed-claim` to replay that control check.
