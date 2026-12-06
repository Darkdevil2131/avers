# Measured curing-value discrepancy checks

A draft can be wrong even when its number is not in another age column.
For an already-bound absolute compressive-strength cell, the check now cites
the measured value and the exact native cell whenever the reported value
and draft value disagree beyond their printed precision. It preserves the
specific wrong-age warning when a unique alternate age matches. This is a
comparison within the cited experiment, not a statistical test or an
automatic scientific verdict. A different mix, an ambiguous or unavailable
cell, or a missing archive must not be treated as a contradiction.

The two development cases use actual, openly licensed published evidence:

| Original | Exact result checked | Missing control |
| --- | --- | --- |
| [DOI 10.3390/ma17143408, Table 3](https://www.mdpi.com/1996-1944/17/14/3408#materials-17-03408-t003) | PC_FPP_0.2%: 30.0 MPa at 28 days, logical row 4 / column 3 | The no-fiber control reports no 90-day value |
| [DOI 10.3390/ma16155222, Table 6](https://www.mdpi.com/1996-1944/16/15/5222#materials-16-05222-t006) | J4: 21.1 MPa at 28 days, logical row 4 / column 6 | The table tests up to 56 days, not 90 days |

Each replay tests a deliberately incorrect draft value (40.0 MPa), the
correct value, a rounding-compatible draft value, a wrong-age transfer,
and an unavailable result. Those inputs are test queries, not additional
scientific observations. The test checks the authenticated draft flow,
archive integrity, exact cell binding, report replay, preservation of the
original upload and continued abstention without a reviewed verdict.

```sh
for id in 11277989 10419802; do
  curl -fsSL --max-time 60 \
    "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&metadataPrefix=pmc&identifier=oai%3Apubmedcentral.nih.gov%3A${id}" \
    -o "/tmp/ares-${id}.xml"
done
python -m scripts.curing_value_audit --archive /tmp/ares-11277989.xml
python -m scripts.curing_value_audit --study transposed --archive /tmp/ares-10419802.xml
# Separate live probe with a blank project, no paper ID or answer in provider queries:
python -m scripts.curing_value_audit wrong_value
```

These are two known software development cases. They do not measure
independent scientific accuracy or prove production deployment.
