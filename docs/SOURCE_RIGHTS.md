# Scholarly source rights

The versioned registry in `ares/source_rights.py` owns the anonymous HTTPS
routes used by the default providers. It authorizes **routes and content
purposes**, not articles or claims. It does not allow redirects to publisher
pages, user-provided URLs, a paid provider, or unrestricted crawling.

| Provider | Permitted use | Reuse basis |
| --- | --- | --- |
| Europe PMC search and DOI metadata | Bibliographic leads | Selected catalogue fields only |
| NCBI E-Utilities search/summary, PMC ID Converter | Citation/identifier discovery | Bibliographic fields or identity mapping only |
| Crossref public works API | Abstract as a lead; not a paper or stance premise | Active CC BY 4.0 version-of-record declaration |
| Europe PMC fullTextXML, PMC OAI | Preserve licensed article JATS and exact passage anchors | Explicit supported main-article CC licence; identity and original hash required before reporting a verified archive |
| PMC BioC | Preserve a licensed normalized representation and its original response | Matching article and explicit supported BioC licence; do not infer a Creative Commons licence version not reported |

New parsed records carry a `source_rights` receipt at ingestion. It records the
policy version, provider, content scope, reuse basis, exact licence if supplied,
and archive datestamp or deposit version if available. An OAI datestamp is
archive metadata, not an article revision or publication date. No receipt asserts
the current correction/retraction status: it is `not_checked`. Old sources are
not backfilled or redescribed. A corrupted archive does not produce a verified
original receipt. Rights are not quality, scientific certainty, or permission to
reuse embedded third-party figures, data, supplements or assets.

If a main article declares an unsupported or conflicting licence, its full text
is rejected rather than following incidental permissive links or trying a
different representation to get around the declaration. Missing licence
metadata on one representation is not an affirmative grant; an approved
fallback may be accepted only with its own article-level licence and identity
checks. Metadata and eligible abstracts stay nonprimary, even when a discovery
service calls the underlying article open access.

Verification here checks authorized route selection, rights and provenance; it
does not measure cross-domain recall, retraction coverage, or independent
scientific acceptance. No new providers or discovery permissions are enabled.

Provider references:
[Europe PMC REST](https://europepmc.org/RestfulWebService),
[PMC developer APIs and article-specific terms](https://pmc.ncbi.nlm.nih.gov/tools/developers/),
[Crossref public metadata and abstract rights](https://www.crossref.org/documentation/retrieve-metadata/rest-api/).
