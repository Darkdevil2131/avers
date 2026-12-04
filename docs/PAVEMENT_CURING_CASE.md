# Pavement concrete: before/after measurement-binding case

The validation case was frozen against merged PR #86
(`58a65d76e29222bcf40d58be9a0476fe6164a2f5`) before running ARES.
[Primary study and original measurements](https://pmc.ncbi.nlm.nih.gov/articles/PMC11547718/),
DOI `10.3390/ma17215352`, CC BY 4.0 verified in the NCBI OAI record.
For this structure-qualified case, the article abstract reports the results
in two adjacent sentences; methods are in sections 2.3–2.4. For the same
3.84 kg/m³ waste-PET-fiber mixture at 28 curing days, the study reports
42.5 MPa compressive strength and 7.0 MPa flexural strength.

| Development check | Expected |
| --- | --- |
| Correct compression value, 42.5 MPa at 28 days | Exact mixture and 28-day result; no swap flag |
| Swapped compression value, 7.0 MPa at 28 days | Cite both outcomes from the same dose and age; flag for review |
| Added 90-day compression assertion | No matching 90-day result in the target; abstain |

The approved public query omits the DOI, PMCID, title, test age, dose,
strength values, and private draft wording. Use a separate fresh,
authenticated project per claim. Run the preloaded test separately to
isolate retrieval and selection from archive discovery.

## Failure and narrow repair

The original baseline retrieved the right measurements in a citation
but did not rank the measured pair in its findings. One archive-only
run ranked a published **requirement** ahead of the observed result.
The patch uses the existing citation budget and an identity-checked
open archive. It preserves the original offsets and requires an explicit
same-paragraph mixture, fiber dose and paired outcome results with
matching curing ages. It does not combine studies, paragraphs or
different conditions. An exact swap yields a reviewer action, not an
automated scientific verdict.

On the verified, preloaded OAI archive the two positive findings moved from
0/2 to 2/2 exact first/any; only the swapped claim got the outcome flag.
The 90-day claim remained inconclusive. A separate replay of the original BioC
archive collected during live testing produced the same result on the patch.
All original uploads, access
checks and report findings replays passed. No changes to the database
schema or agent dispatch. Revert the code to restore earlier selection,
but retain the patched verifier to replay reports with the new policy.

## Run the check

From the repository root with locked dependencies installed:

```sh
PYTHONPATH=. python scripts/pavement_curing_case.py \
  --output /tmp/ares-pavement-discovery.json correct swap gap
```

For the distinct provided-corpus experiment:

```sh
curl -fsS --get 'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/' \
  --data 'verb=GetRecord' --data 'metadataPrefix=pmc' \
  --data 'identifier=oai:pubmedcentral.nih.gov:11547718' -o /tmp/PMC11547718.xml
PYTHONPATH=. python scripts/pavement_curing_case.py \
  --archive /tmp/PMC11547718.xml --output /tmp/ares-pavement-archive.json correct swap gap
```

The BioC replay uses the same command with a verified saved BioC JSON
file and `--archive-format bioc`.

The patch was informed by this case. Keep it in the development
regression suite, not an independent holdout. Scientific appraisal,
unseen cross-domain performance and production hosting remain open.
