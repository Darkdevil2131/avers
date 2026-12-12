# Dated literature leads

The hypothesis follow-up view screens bounded title matches in the records already
available to the investigation. It uses the run's recorded UTC creation date as
an **exclusive calendar-day cutoff**. The screen does not replay a historical
provider index. An article published on the cutoff date cannot establish
precedence at calendar-day precision.

A dated lead needs (1) overlapping title terms, (2) a canonical DOI or PMCID and
(3) a consistent explicit publication date earlier than the cutoff. Europe PMC
metadata contributes its structured `firstPublicationDate`. A timestamp in
citation prose, an archive/retrieval date, or a year alone is not enough. An
undated NCBI summary can still appear as an unverified bibliographic lead. An
explicit bibliographic DOI/PMCID alias can deduplicate copies or exclude a lead
from the same publication that anchored the proposal. Conflicting identifiers or
dates are not resolved heuristically. A shared identifier groups publication
copies, not independent experiments.

The report and replay preserve the cutoff, date and identifier on dated leads,
and identify unverified leads separately. This stage makes no additional
requests beyond the existing bounded title search; only public question terms
can be sent in that stage. It never sends proposal or citation text to a provider.
No result, including no title overlap, is proof of novelty or a scientific verdict.
Scientific prior-art completeness and retrieval recall remain unvalidated.

Development check: the publisher lists 2023-07-25 for DOI
[10.3390/ma16155222](https://doi.org/10.3390/ma16155222). The open Europe PMC
metadata returned the same date and PMCID PMC10419802. The regression uses this
known benign materials example to test cutoff, alias grouping and self-citation,
not separate study independence or discovery.
