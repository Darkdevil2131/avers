# Webb observation-file provenance development case

The [first paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC11424479/) and the
[follow-up, §II](https://arxiv.org/html/2603.08780v1#S2) both discuss the Eps Ind
system. The follow-up uses new photos as well as earlier data; the overlapping
target, authors and reference star do not establish independent replication.

We downloaded complete original FITS products using the [STScI public-data
mirror](https://registry.opendata.aws/mast-jwst/) without an account or API key.
The observations and expected filters were cross-checked against the
[GO 2243 plan](https://www.stsci.edu/jwst/phase2-public/2243.pdf) and
[GO 5037 plan](https://www.stsci.edu/jwst/phase2-public/5037.pdf). The observed
dates, targets, masks, exposure types and filters come from the original
primary FITS headers, not from the proposal or file name alone.

| Science target | Programme / observation | Date (UTC) | Filter |
| --- | --- | --- | --- |
| Eps Ind A | 2243 / 7 | 2023-07-03 | F1550C |
| Eps Ind A | 2243 / 8 | 2023-07-03 | F1065C |
| Eps Ind A | 5037 / 2 | 2025-05-10 | F1140C |

A file from the 2023 observation, a same-date **DI Tuc** calibration-star
file, and a same-visit **target-acquisition** file all fail the 2025
science-product identity check. The reference star even shares the filter.
The acquisition file shares the visit and target but uses FND and reports
`MIR_TACQ`, not `MIR_4QPM`.

The [replay receipt](webb-fits-provenance-case.json) gives direct original
file links, byte lengths, SHA-256 digests, selected header values and
exact mismatched fields. The archive may reprocess and replace files;
compare hashes before citing a checked copy. A digest match verifies
byte identity with this particular development run, not scientific validity.

Run the same read-only probe from the repository root:

```sh
mkdir -p /tmp/webb-fits
python -m scripts.webb_fits_provenance_case --list-urls |
while IFS= read -r url; do
  curl -fsS --max-time 60 --max-filesize 4000000 "$url" \
       -o "/tmp/webb-fits/${url##*/}" || exit 1
done
python -m scripts.webb_fits_provenance_case /tmp/webb-fits > /tmp/webb-receipt.json
cmp /tmp/webb-receipt.json docs/webb-fits-provenance-case.json
```

This is an offline development verifier after an explicit download. No FITS
bytes are embedded or served by ARES, no product pixels were analyzed, and
no scientific stance or independent confirmation follows. It does not change
the production collector, public API, or publisher-pointer policy.
