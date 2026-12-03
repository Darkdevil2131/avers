# Publisher data pointers in ARES

For identity-checked, openly licensed JATS records, ARES can surface a publisher's
explicit MAST link from the article's Data availability section. Evidence views
and the combined draft review PDF identify the section and paragraph. When the
paragraph names one clear JWST programme and observation, ARES preserves those
identifiers. The structured report retains the archived article SHA-256. ARES
does not request the linked URL, download observations, verify dataset licensing,
infer observational independence, or treat the pointer as an evidence verdict.

The current slice reads explicit HTTPS MAST links only. Other archives, query
URLs, sources without a checked identity, and BioC records without JATS link
markup keep their existing behavior. Existing saved reports are not rewritten;
test from a fresh import. The original licensed paper archive remains separate
from the dataset pointer.

## Implementation check on genuine publisher material

The original [WASP-39b CO₂ paper](https://www.nature.com/articles/s41586-022-05269-w)
names [MAST](https://mast.stsci.edu), JWST programme 1366 and observation 4 in
its Data availability statement. The licensed NCBI OAI article record
(PMC9946830; verification archive SHA-256
`6967857f95e18b41f931601987b8e1c8e5466428b0a2f24c8c8c32ce9d0de8aa`)
passed ingestion and the draft-review API and export using a disposable
SQLite queue and opt-in LangGraph. This is a known-paper product workflow
check, not independent scientific acceptance.

Re-run the setup and input in [WASP-39b draft review](WASP39B_DRAFT_CASE.md).
The combined report should show the publisher-stated pointer, programme,
observation, and an explicit notice that data reuse is not verified. Tests
also reject a non-MAST hostname that resembles the official one.
