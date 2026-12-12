# Original PDF table evidence (development verification)

The authenticated PDF upload pipeline preserves simple numeric text-layer
grids next to a literal table caption above or below the grid. It checks
stable row/column alignment, nonoverlapping columns, and consistently
numeric values. The new extractor handles some two-column pages and
side-by-side tables. It does not interpret a caption or infer which
missing or merged header belongs to a score.

After uploading a permitted PDF, inspect the existing
`GET /projects/{project_id}/sources/{source_id}/document` response for
candidates and their offsets. For new uploads, use
`GET /projects/{project_id}/sources/{source_id}/pdf-table-cell` with
`page` (1-based), the explicit `table` label such as `Table 6`, a
literal caption `scope`, the literal `row` label, and a `column` header.
Rows are numbered from the first data row; column 1 is the row label.
Offsets are zero-based Unicode slices in the stored layout-preserving
source text (end exclusive), not PDF graphics coordinates. A candidate
returns literal caption, row/header, and value spans, the page and
coordinates, and both the archived PDF SHA-256 and the extracted text
SHA-256. It requires reviewer verification and is never a verdict.
Nonunique or mismatched qualifiers are inconclusive; a corrupt archived
PDF is not served as evidence. Existing generic layout hints remain
available under their previous method and are not eligible for this lookup.

## In the draft review workspace

From **Source library → Review draft claims**, open **Check a value in an
original PDF table**. Choose an active PDF in the same project, then enter
the physical PDF page, printed table label, literal caption words, exact
row label, and column heading. The panel shows the literal value and its
source location, lets you download the original, and keeps lookup results
out of the assessment, report, and revision. Selecting the draft itself
does not make it independent evidence. Retracted and excluded sources no
longer qualify for a table lookup, though their archived originals remain
inspectable to authorized project members. No unique match is inconclusive;
an unavailable source or failed integrity check is reported separately.

To replay the browser path in a disposable workspace with the same two
publisher originals, build the UI with `cd web && npm ci && npm run build`.
From the repository root, with the existing backend and PDF tooling
installed, run:

```bash
python -m pip install playwright==1.57.0
python -m playwright install chromium
python -m scripts.browser_publisher_tables /path/to/P19-1102.pdf /path/to/N18-1202.pdf
```

The browser replay uses real login, uploads, the draft-review screen, and
original downloads. It checks the four exact values, all ten mismatched
lookups, identical downloaded bytes, and no report or draft writes.

## Two publisher-original replays

| Source | Page/table | Literal scope and row | Result |
| --- | --- | --- | --- |
| [Fabbri et al., Multi-News](https://aclanthology.org/P19-1102.pdf#page=7) | PDF p. 7, Table 6 | Multi-News dataset, Hi-MAP (Our Model) | R-1 43.47; R-2 14.89; R-SU 17.41 |
| [Peters et al., ELMo](https://aclanthology.org/N18-1202.pdf#page=7) | PDF p. 7, Table 5 | WSD F1, CoVe, First Layer | F1 59.4 |

The first page layout interleaves one right-column table with left-column
prose. The second places two distinct tables side by side, and both use
the same model names. Each lookup abstained on wrong page, table, scope,
row or metric controls (10 total). The verified response spans matched
the stored source text and the archived PDF download matched the
publisher bytes. These are exposed, user-supplied development PDFs, not
autonomous discovery, ranker accuracy, or scientific sign-off.

To replay with publisher downloads on disk, without redistributing
either PDF, install the existing dependencies and PDF tools, then run:

```bash
python -m scripts.replay_publisher_tables /path/to/P19-1102.pdf /path/to/N18-1202.pdf
```

The replay pins both original SHA-256 hashes and uses the real authenticated
upload, lookup and original-download endpoints in a temporary project.
OCR-derived tables, grouped/multiline headers, missing values, complex and
merged cells, figures and table-free pages may be skipped. A missing match
is not evidence against the requested value. Existing uploads are not
rewritten or silently reprocessed. No ranker, assessment or deployment
behavior changes.

## Archival PDFs with OCR text already embedded

An image-backed scan does not become a dependable table merely because
`pdftotext` finds words. For new uploads, a bounded Poppler image inventory
checks for a raster with page-like dimensions. Text remains available at
exact stored offsets but is marked `ocr` with `ocr_origin: embedded_scan_text`.
A small image on a normal page does not trigger this classification. When
the image inventory cannot complete, the stored text is marked
`unverified_text` and table lookups withhold a value. The existing local OCR
budget for blank text layers is unchanged. No scan cell is automatically
reconstructed or used for a verdict.

Two unmodified archival reports were downloaded from NASA NTRS, which
records public-use permission: [NASA-CR-115707](https://ntrs.nasa.gov/citations/19720021187)
and [NASA-TM-79730](https://ntrs.nasa.gov/citations/19780014063). In the prior code
both scoped table pages looked like native text. The new path flags the
embedded OCR on those pages, supplies an explicit `parser_uncertain` status
and directs researchers to the original without supplying a numeric value.
The extracted text hash and the original downloads are unchanged on these
files. This is an exposed archival development check, not broad scan accuracy
or validation of automatic OCR table extraction.

Download the two originals as `19720021187.pdf` and `19780014063.pdf`, then run:

```sh
PYTHONPATH=. ARES_LEXICAL_ONLY=1 ARES_CLAIM_REVIEW=off \
    python -m scripts.replay_archival_scans /path/to/originals
```

The replay checks the original hashes, actual API, table abstention and
outsider denial. It uses a temporary project and does not redistribute the
scans. Existing stored snapshots are not silently reclassified. This
conservative test does not detect every scan layout, such as pages tiled with
individual small images. An image-backed page with genuine overlaid text
is intentionally directed to visual review rather than presumed exact.

On new uploads, repeated full-width or full-height raster strips at the same
resolution covering at least 90% of the other dimension trigger manual
review. Image placement is unknown, so overlaps can trigger this warning
and small mosaics can escape it. ARES preserves the text and original.
It does not identify these pages as confirmed OCR. Historical snapshots
retain their recorded classification.

The cell reader reconstructs the requested table from the stored page text
before returning any candidate. A valid number at valid offsets is insufficient
if the saved row or column assignment disagrees with that reconstruction.
A bounded or inconsistent reconstruction leaves the lookup inconclusive.
