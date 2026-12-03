# Original evidence in a report

The report lists one entry per cited source, with the source record link,
recorded license, passage labels and the hash of the text used by ARES.
A separate original-file hash is shown only for an eligible archive. The text
hash and file hash cover different bytes and are not interchangeable.

Downloadable originals are restricted to the current project's cited sources:
project-uploaded PDFs, identity-checked open JATS XML, and identity-checked
open NCBI BioC JSON. Uploads are not treated as publicly licensed, and ordinary
user-supplied text, metadata-only hits, unchecked identities, or unclear archive
rights do not yield an original-file download. The service does not fetch
anything during download. It verifies the original file hash and returns the
file as an attachment. If a source's review changed after the report, the
source card warns the reader to review its current status.

Verification: an API/worker run against the [real Europe PMC article
archived as PMC4383902](https://pmc.ncbi.nlm.nih.gov/articles/PMC4383902/)
linked three exact passages to one source record and returned 44,934 bytes of
the original NCBI BioC archive with the recorded SHA-256. This tests
provenance and delivery, not scientific correctness or astronomy image support.
