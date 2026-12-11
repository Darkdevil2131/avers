# Keep optional evidence visible in report downloads

The opt-in `semantic-review-reserve-v1` and `integrated-protected-v2`
workflows can retain quotes separately from their three primary findings.
Before this change those extra quotes appeared in report JSON and the
workspace, but Markdown and PDF downloads omitted their separate review
section. They might still appear buried inside a cited passage.

Exports now include a bounded **Additional quotes for review** section.
Each entry records its citation, original source URL, original character
offsets and source-text SHA-256. Exact text is copied only when the existing
approved-source reuse rules allow it; otherwise the location and source
link remain. Source or evidence-review changes withhold this optional
section's quotes and ask the researcher to rerun.

The projection validates exact correspondence to a distinct cited primary
span, policy identity, the existing two-review-quote cap and recovered
passage provenance. Invalid records fail closed. Archived replay already
validates source-text hashes and exact spans and now produces the same additional
section. Saved report payloads and Markdown are not rewritten.

## Scope

These opt-in extras are currently generated only for supported standalone
evidence-only runs. Selected draft claims do not generate them. This change
does not broaden that scope, change the default selector, alter primary
ranking, grant an evidence stance, add revision candidates or approve edits.
The original source artifact remains unchanged. A quote's exact location
does not certify its scientific interpretation.

## Verification

```sh
python -m pip install -r requirements.lock
python -m pytest tests/test_review_quote_export.py -q
python -m pytest -q
```

Fourteen new software checks cover authenticated queue-to-report exports,
PDF text extraction, Markdown/replay equality, outsider denial, original
archive bytes, unchanged saved reports, changed-source withholding,
unknown reuse permissions, altered text/offsets/source identity, duplicated
quotes, bounds and wrong policy/provenance. Synthetic fixtures test these
software boundaries only and are not scientific performance evidence.

The existing real-paper review-reserve CI now also runs for these export
changes: fixed 30, fixed 80, sealed confirmation cohort and three original
archive checks. Its separate primary/review-only counts must remain
unchanged. Existing PostgreSQL, browser and container checks run on the PR.

- Verified locally: all 14 new export checks.
- Verified locally: 524 backend tests passed, 10 PostgreSQL tests skipped.
- Pending at commit preparation: PostgreSQL, browser and real-paper CI;
  exact outcomes are linked in the PR.
- Not Run: new scientific ranking or stance evaluation; ranking is unchanged.
- Blocked: independent scientific sign-off and intended permanent zero-cost
  host acceptance. No deployment or main merge is performed by this change.

The same PR preserves the previously uncommitted
[PR #112 per-case measurement receipt](joint-context-results-2026-12-11.json)
and its rejection decision. It records the old experiment; it is not a new
accuracy claim for current main.
