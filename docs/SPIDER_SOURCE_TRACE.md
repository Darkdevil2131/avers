# Spider source trace and original-evidence checks

ARES keeps its existing consented, bounded literature collector. The worker
can use official Crossref, Europe PMC and NCBI catalogues; it does not follow
arbitrary websites, download from a user-supplied URL, or bypass access and
reuse restrictions. Literature search is not scientific validation.

New reports label each citation as a verified open archive, a verified private
upload, a project-supplied excerpt, a catalogue record, an abstract, or an
unverified original. The exact source offset is retained. For supported archive
formats, ARES checks source identity, reuse metadata, original bytes and the
original checksum. A verified archive is not proof of the claim, independent
corroboration, or permission to redistribute an unrelated dataset.

Catalogue records, abstracts, and unverifiable archived originals are discovery
context. They do not count as result observations, do not feed the automated
claim screen, and do not supply support or contradiction through a reviewed
link. Explicit project-supplied exact quotes remain distinguishable from
verified originals, and exact-span and reviewer-context requirements still
apply. Reported study conflicts require a comparison of methods, conditions,
units, and uncertainty. New review guidance names the mismatching context
fields or the primary material needed instead of presenting a search miss as
contradiction.

If a draft run enabled both external literature collection and Crossref,
and its candidates feature a single eligible discovered abstract with no
verified original among its leading findings, ARES can use one existing
full-text slot to check the exact same DOI through the approved NCBI/Europe
PMC routes. Ambiguous DOI candidates are not promoted. The DOI comes from
the actual catalogue result, never from a guessed title or a private draft
value. The check does not increase the two-search or four-document budget.
An unavailable, unlicensed or mismatched copy is not treated as verified.

## Observed development checks

- **Fresh, no paper ID supplied:** the existing [pervious curing case](PERVIOUS_CURING_CASE.md)
  found the original open archive for [PMC11277989](https://doi.org/10.3390/ma17143408).
  The exact measured table evidence ranked first, other returned abstracts were
  labeled discovery context, replay and downloadable original verified, and the
  report remained inconclusive without a reviewed verdict.
- **Same-paper fallback:** replayed the genuine licensed Crossref deposit for
  [DOI 10.3390/ma15041407](https://doi.org/10.3390/ma15041407) while holding the
  alternate catalogue branch empty to exercise the fallback. The real NCBI ID
  converter mapped the DOI to PMC8880220, the original NCBI XML was downloaded
  and verified, and the abstract remained separately labeled. The DOI and PMC
  identifier were not inserted in either search question. Original download
  integrity and replay passed. This is a recorded-abstract transport check with
  a live original fetch, not an unseeded discovery or scientific acceptance result.

## Scientific CI checks two separate paths

Public SciFact benchmark abstracts remain useful for offline retrieval and
model diagnostics, but are not grounds to bypass the production source rule.
The CI job checks that authenticated abstract-only jobs remain inconclusive,
then runs the pinned model offline on those retrieved benchmark spans and
on known rationale spans. Its per-case artifact labels the offline screen
separately from the actual product screen, and retains partial diagnostics
if a case fails. A separate real licensed original exercises the product
screen. Neither result is an independent release score.
