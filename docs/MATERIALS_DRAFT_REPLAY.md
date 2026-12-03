# Materials draft review on three published papers

This development replay loads three genuine CC BY NCBI PMC OAI article
records into one disposable project. The PDF notes pose questions about
those papers; they do not supply experimental data. Source IDs and
annotated methods spans are not included in the worker questions. Because
the papers are preloaded and the cases come from the existing materials
baseline, this does not measure discovery, a held-out cohort, or scientific
accuracy across domains.

| Annotated case | Full methods sentence | First finding | Other project draft citations before → after |
| --- | --- | --- | --- |
| [Latex cobinder coating](https://pmc.ncbi.nlm.nih.gov/articles/PMC7918373/) | Retrieved | Correct conditioning values: 23 °C, 50% RH, 24 h | 0 → 0 |
| [TPS/PBAT film strips](https://pmc.ncbi.nlm.nih.gov/articles/PMC12939795/) | Retrieved | Correct conditioning values: 25 °C, 50% RH, 48 h | 1 → 0 |
| [Waterborne acrylic coating test](https://pmc.ncbi.nlm.nih.gov/articles/PMC11052362/) | **Missed** although the paper was cited | No exact match | 2 → 0 |

The third case contains tolerances rather than exact test setpoints. The
annotated sentence was never surfaced, so this workflow test does not
establish that the system correctly interprets those tolerances. All three
unreviewed scientific assessments stayed inconclusive. The authenticated
workflow returned the original OAI XML byte-for-byte for cited articles,
denied a different user access, preserved each original PDF, and generated
the combined PDF; it did not approve a revised draft.

## What changed

Baseline `7e7ec07` allowed one researcher's earlier uploaded draft to
appear in another draft's scientific report. When reviewing a draft, ARES
now omits registered draft inputs from candidate retrieval and does not
treat them as corroboration even if a user links them as support or
opposition. A stored report relying on a source later registered as a draft
is marked stale; its archived text is not silently rewritten. The change
does not apply to ordinary, non-draft searches.

## Reproduce

```sh
mkdir -p /tmp/ares-materials-archives
for id in 7918373 12939795 11052362; do
  curl -fLsS --get 'https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/' \
    --data 'verb=GetRecord' --data 'metadataPrefix=pmc' \
    --data-urlencode "identifier=oai:pubmedcentral.nih.gov:$id" \
    -o "/tmp/ares-materials-archives/PMC$id.xml"
done
ARES_LEXICAL_ONLY=1 ARES_ORCHESTRATION=langgraph PYTHONPATH=. \
  python scripts/materials_draft_case.py /tmp/ares-materials-archives
```

Checked OAI response digests, in table order (provider snapshots can change):
- `cfc0a72ae8856a20c826c32a38bc54ed7f24ddc65bb4a8349bd55986eff34614`
- `297474629f4efe812d1536becbf015be07e928e6af5f361c28d1970f3d111960`
- `ac17bff091f53264a2fbc16be105d5e304ae9b0edd3a9a9f0f94bd74cc2037ff`

## Laboratory test methods recovery

A paired repeat against main `6c4c1af` used the same three JATS records
and the same authenticated, queued LangGraph workflow. The acrylic
article was already cited, but keyword rank 8 overall was below the
three-passage limit for its snapshot. Changing that limit to four
alone did not recover the sentence.

When a draft question explicitly asks for testing temperature and
relative humidity under laboratory conditions, ARES now checks already
retained passages for a full, topic-matched conditions sentence. If
missing, it may search up to 16 local candidates and retain one extra
passage from an already represented archived article, using an empty
slot or replacing a repeat passage. It does not remove the first
nonduplicate study passage, widen the final result budget, change
ordinary search, call an external provider, or ingest new sources.

The exact annotated first finding rose from **2/3 to 3/3**. The two
conditioning cases were unchanged. The acrylic article's published
tolerance sentence was surfaced verbatim at its archived offset, but
the report emitted no point-valued conditions for it. All verdicts
remained inconclusive without human evidence review. This is a
known-corpus development regression, not independent validation.

Use `--require-exact` with the command above to treat any missed first
methods sentence as a regression. The archive response hashes in this
paired run were, in table order:

- `1dacabada57945fe9e86d95520a73a6aaf8fdbb81942332c7a31507b1e3cffd3`
- `858b8e4578ad70c96dd572c7a6a2b25cb964e0f498b96eb52823f16ef4ad781c`
- `1cbb280a057da830f90bec8c2578a0b84b77d5e7b5fa82c586d64ac8971c4589`
