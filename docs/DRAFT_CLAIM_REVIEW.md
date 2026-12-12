# From uploaded draft to a research run

Upload a permitted PDF and select an excerpt from the preview, or select
**Review draft claims** on an existing active PDF in Sources. The preview
shows exact text with its page and extraction method. OCR passages are
explicitly marked for checking against the original. A user chooses the
excerpt; the extractor does not certify it as a claim or infer a verdict.

Selecting an excerpt records the original span as **neutral author-draft
provenance** and opens the research form with the claim selected. It does not
start a job or send the text to external providers. Submitting the research
form creates the run with the existing external collection controls. That
run excludes the draft's exact source-text digest from retrieval, including
exact copies. The report retains the author excerpt and flags it as
non-independent during reviewed assessment. The saved PDF is unchanged.

Validation used the genuine CC BY [Europe PMC article, PMC4383902.1](https://pmc.ncbi.nlm.nih.gov/articles/PMC4383902/)
from the NCBI Open Access archive. Real upload, page-scoped excerpt, claim
registration, exclusion, archived replay, and PDF report export all passed on
the LangGraph path. With only the draft available, the conclusion stayed
inconclusive. This is a functional test, not scientific acceptance and not
automatic review of all claims in a paper.

## Review several excerpts together

Choose up to eight excerpts, across pages, then choose **Queue selected
claims**. Public literature lookup is off by default; enable the checkbox
only if sending the selected excerpt text to permitted discovery providers is
appropriate. The batch is admitted atomically under the existing project
limit of 20 active jobs. Repeating the same excerpt and search-mode selection
returns the existing run rather than queueing another. Individual runs still
use the configured existing research worker.

**View or refresh combined review** shows the latest run per selected claim
for that source, including claims that are pending, cancelled, failed, or
have not been started. Download the combined review PDF to retain claim
locations, statuses, cited results and next steps in one file. It is capped at
the latest 40 draft claims. It does not modify the original draft or claim to
review every sentence automatically.

A real [open-access PMC4383902.1](https://pmc.ncbi.nlm.nih.gov/articles/PMC4383902/)
PDF passed upload, batch selection on three pages, queued-to-completed
transitions, independent draft exclusion, replay and combined PDF export on
the local LangGraph path. All three claims correctly remained inconclusive
when the draft was the only source. This does not validate science accuracy
or production hosting.

## Passage coverage by page

The draft packet and its PDF show how many eligible exact passages are offered,
selected, and completed, plus how many completed runs have no known stale source
or review records. Repeat selections of an identical span count once. The UI can
open excerpts on pages with unselected passages. Pages with no extracted text and
per-page limits are explicit. Counts describe the current packet (latest 40 saved
claims), not all assertions, figures, tables or unextracted text in the draft.
A completed run is not scientific verification.

## See which suggested passages are missing from the review

The combined review now reports exact flagged passages per page under both
standard and opt-in quantitative suggestion modes. It distinguishes selected,
completed, current without known stale evidence, and not in the displayed
packet. The JSON and downloaded review PDF keep both modes. These numbers do
not establish claim recall, scientific correctness, or coverage of unreadable
text, figures, tables, and unflagged statements. A truncated packet is not a
record of all prior selections.

After opening the combined review, use **Review suggestions on page …** and
**Stage visible unselected suggestions** to preselect up to the existing
eight-excerpt batch limit. The shortcut excludes saved and locally skipped
passages, is unavailable for truncated packets, and never queues jobs or
searches externally. Review the selected excerpts and choose when to queue.

Reproduce the coverage/export check on two verbatim passages from the CC BY
[pervious concrete study](https://doi.org/10.3390/ma16155222):

```sh
curl --fail --location --max-time 60 \
  'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A10419802' \
  -o /tmp/ares-draft-coverage-source.xml
python -m scripts.draft_suggestion_coverage_case --archive /tmp/ares-draft-coverage-source.xml
```

The development check puts two exact published passages on separate PDF pages.
It verifies one standard suggestion versus two quantitative suggestions,
authenticated queue and completion counts, original bytes, and the review PDF.
It runs no external discovery or model; the two completed reports remain
inconclusive rather than allowing the report to cite itself as proof.


## Inspect the specialist and Critic for each claim

For runs with a recognized domain, the combined review and its PDF show the
specialist's literal context checks and the separate Critic's provenance
checks next to each other. Candidates use the same citation and extracted
character coordinates as the individual report. The packet does not add
candidate text, a new stance, or evidence of independent confirmation. When
the source or review links change, these saved checks are withheld until a
fresh report is available. A run without a bounded specialist does not gain
a specialist result just because it appears in the packet.

To replay the two stages using the genuine CC BY materials archive above:

```sh
python -m scripts.draft_domain_checks_case --archive /tmp/ares-draft-coverage-source.xml
```

The authenticated batch run exercised three candidate checks, verified exact
archive text for at least one candidate, preserved the original uploaded PDF,
and exported both stages. All candidates still required independent
corroboration; the claim remained inconclusive. This was a known-source
development replay, without autonomous discovery or scientific acceptance.

## Reading a prose column next to a table

On newly ingested text-layer pages, ARES may separate a left-hand prose
block from an adjacent captioned table when bounded PDF text geometry proves
every line matches the existing layout text and the two regions do not overlap.
The offered excerpt retains exact stored-text offsets and supplies original
line boxes in PDF points from the top-left of the page. Table rows and their
value text stay intact. Ambiguous layouts, figures, older indexed snapshots
and OCR pages do not get this reconstruction. Review the original on any
page flagged for layout inspection.

For supported PDF tables with grouped headings, enter the full column path,
such as `Walking / MAPE`. For the supported single-subject strength layout,
use the exact material named in the caption for both scope and row; for
example, request `Compressive Strength [MPa] / 28 Days`. The result labels
the caption subject separately from a printed row. These are read-only,
provenance-checked review candidates, not claim verdicts or automatic edits.
