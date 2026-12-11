# Eps Ind A: trace a Webb observation to the archive

The [peer-reviewed original study](https://pmc.ncbi.nlm.nih.gov/articles/PMC11424479/)
reports Eps Ind A observed with JWST/MIRI at 10.65 and 15.50 μm. In Data
availability the authors direct readers to MAST and name General Observer
programme 2243. The [STScI Cycle 1 programme list](https://www.stsci.edu/jwst/science-execution/approved-programs/general-observers/cycle-1-go)
also lists 2243 under MIRI/Coronagraphy. The bytes parsed here are the
official CC BY 4.0 NCBI JATS article, not FITS images.

The baseline finds the exact wavelength passage and the MAST link but omits
the programme in both the report and claim-review PDF. The extended
data-availability parser keeps the explicitly named programme with the
verified archive hash. It does not take Spitzer or VLT programme numbers
from the same paragraph, invent an observation/visit number, or treat this
publisher pointer as a downloaded dataset or verified independent exposure.
The report remains inconclusive without reviewed direction.

Reproduce through the authenticated draft upload, queue, worker, report and
PDF. The probe verifies the source bytes, authorized download, outsider
denial and replay. The baseline fails the exact programme assertion.

```sh
curl -fsSL --max-time 60 \
  'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A11424479' \
  -o /tmp/ares-eps-ind-a.xml
python -m scripts.space_archive_pointer_case --archive /tmp/ares-eps-ind-a.xml
# Separate end-to-end discovery attempt with no preloaded paper:
python -m scripts.space_archive_pointer_case
```

This is a single development case, not independent Space validation.

## Natural-language discovery and exact methods recovery

The earlier natural-language search split the target into generic tokens. A
shorter query could find the paper without returning the relevant methods
passage. The bounded discovery path now keeps a supported Bayer primary
designation together, when the draft fingerprint and approved question both
name the target and specify MIRI coronagraphy. It prefers the official XML
archive for initial papers so the full Data availability section can survive
collection. It neither supplies a paper ID nor sends the draft's proposed
measurements to the literature providers.

Within already retrieved, verified XML originals, ARES can recover one
contiguous methods sentence that explicitly names the same primary target,
the instrument, coronagraph, observing action and filters or wavelengths.
It retains exact offsets for replay. A companion-only mention, a model
discussion or catalogue metadata cannot stand in for that sentence. This is
retrieval, not a reviewed scientific verdict; the archive pointer is not
proof that the observation files were downloaded or independently verified.

A [separate original-file development replay](WEBB_FITS_PROVENANCE_CASE.md)
also downloaded public GO 2243 and GO 5037 FITS products and checked the
primary-header identities. It does not change the publisher-pointer route
or certify scientific corroboration.
