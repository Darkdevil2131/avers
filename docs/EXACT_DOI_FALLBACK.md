# Exact DOI fallback for a transient archive lookup failure

A fresh, unseeded PET concrete test on main `ac53de7` found the correct
Crossref abstract for `10.3390/ma17215208`. The NCBI PMC ID Converter
timed out, so the numeric job could not prioritize its full text and
did not recover the annotated result. A separate direct check resolved
the DOI to PMC11547433 and fetched the open archive, showing that the
failure was intermittent, not missing literature. In that same fresh
baseline, the trend job fetched the correct BioC full text but missed
its exact result during passage selection. Those are separate failures.

The collector now permits one bounded Europe PMC metadata lookup for the
same exact DOI if the primary converter suffers a qualifying transient
failure. Require a unique open PMC mapping for that DOI. Do not launch
the alternate lookup on a definitive no-match, a rate limit or explicit
cooldown, or after cancellation. The successful mapping still uses one
existing full-text slot. Ingestion still validates the final article's
identity and reuse terms. The report records transport attempts; neither
a timeout nor inability to fetch a source counts as opposition.

The fallback recovered the genuinely published archive in a controlled
replay using a captured exact [Europe PMC metadata result](https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI%3A%2210.3390%2Fma17215208%22&format=json&pageSize=3&resultType=lite)
and the [CC BY primary report](https://pmc.ncbi.nlm.nih.gov/articles/PMC11547433/),
with a simulated primary transport timeout. Direct live retry checks
also timed out, so this replay does not establish live discovery
reliability. Isolated software tests distinguish wrong DOI, closed or
ambiguous mappings, cooldown and cancellation from recoverable failure.

In a fresh unseeded run on the patched build, the numeric question found
the correct Crossref DOI again. Both the primary and alternate identifier
lookups timed out. The numeric result remained inconclusive, and saved
findings replayed. The new route supplies an alternate path and a more
specific failure trace, not a successful live recovery on that run.
