# Reviewed publication identity links

Archive type, DOI and PMC article identifiers are different things. The
dependency audit preserves the existing reviewed spans and scientific
assessment, and adds a link for a PMCID checked at ingestion by an accepted
scholarly provider when the retained original still passes identity, licence,
and SHA-256 verification. Identical verified original bytes can also link
two snapshots independently of how each text layer was extracted. A reviewed,
user-supplied identifier is not itself archive verification. Unverified
archives cannot contribute verified archive keys. No title match or identifier
merely mentioned within a quote contributes to the audit.

In the reviewed report, inspect **Shared study or archive identifiers**.
Linked records are candidates to review together, not evidence of
independent replication. Unlinked records can still be dependent. The
audit does not establish shared participants, reuse of a dataset between
distinct papers, or scientific correctness. Version 2 is checked against
eligible saved review records during offline replay. Historical version 1
reports remain unchanged.

## Development replay with one real paper

[Amagasa et al., 10.2196/10418](https://mhealth.jmir.org/2019/1/e10418/)
is an openly licensed observational device comparison. This check uses
its real NCBI OAI XML, its original NCBI BioC response and an exact body
excerpt submitted in the workspace under its PMCID. The two archival
representations have different text and byte hashes. All three reviewed
records represent one paper, not three studies.

The earlier version linked the two archives through the DOI but left the
PMCID-only reviewed excerpt unlinked. The new version links all three.
The underlying reviewer-entered assessment does not change; no stance
model is run. Exact source spans, authenticated project access, queue,
report, and Markdown replay are exercised. Removing links from the saved
dependency audit makes validation fail.

To repeat, supply the preserved XML and BioC JSON (the script pins their
SHA-256 values). Use --baseline with the same script against the previous
implementation to reproduce the original two-plus-one grouping.

```sh
PYTHONPATH=. ARES_LEXICAL_ONLY=1 ARES_CLAIM_REVIEW=off \
  python -m scripts.replay_archive_identity /path/to/PMC6329418.xml /path/to/bioc.json
```
