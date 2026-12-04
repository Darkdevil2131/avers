# ARES release review checkpoint

Target: December 30, 2026 IST. This is a development checkpoint, not
authorization to deploy, scientific sign-off, or a claim that every possible
defect was found. Baseline: merged PR #80, `ac53de7`.

| Priority | Area | Verified status | Next action |
| --- | --- | --- | --- |
| P1 | Claim-level browser review | A saved assessment, candidate sources, exact reusable quotes and reviewer relationships can now be inspected together. The UI distinguishes missing quotations, collection failures, search limits, stale assessment, and recorded opposition. | Have an independent researcher follow the walkthrough below without coaching. |
| P1 | Small-screen access | Chromium reproduced navigation spilling to 517 px at a 390 px viewport and two rendered login alerts for one rejected token. The login dialog now owns its error and navigation wraps. | Retest with long project titles and a mobile screen reader before the usability review. |
| P1 | Revised PDF | The export previously kept only the first saved next action. It now carries each bounded observed caveat and corresponding next check, unless the report is stale. | Retain real archived upload, approval and revision regressions. |
| P0 for the full scientific scope | Whole-draft research | #80’s live Technology case suggested 3/3 claims but found exact evidence for only 1/2 positive targets. The 90-day item requires matching new evidence. Coverage on one draft is not general recall. | Isolate the trend miss and run new Space, Technology and non-sensitive Medicine cases. Keep supported, conflicting and insufficient evidence distinct. |
| P0 for the full scientific scope | Independent validation | No qualified frozen evaluation or independent scientific sign-off. | Freeze a disjoint cohort, get qualified reviewers to annotate independently, then run the offline scorer. No reviewer is assigned. |
| P0 for production | Hosting and operations | No verified intended ₹0 host. The disposable environment and evidence-only 30-job run are not host or real-model readiness evidence. | On an authorized host, run the documented inference, isolation, restore, rollback and browser rehearsals. No signup or deployment from this checkpoint. |
| P1 | Public operational controls | Documentation describes a private authenticated workspace; public session lifecycle, abuse controls and multi-instance behavior are not release-proven. | Confirm the intended exposure and run the operations checks before relying on a public configuration. |

## Owner walkthrough, then independent usability review

Use a disposable authenticated workspace with the licensed, real case from
[PET draft review](PET_DRAFT_CASE.md). Keep any provided-corpus run separate
from a fresh discovery run. Do not collect personal or unpublished research
data for this walkthrough.

1. Upload the note and open the combined review. Locate the original claim and
   confirm its page. Choose one saved claim and open a source from its card.
2. Find the exact passage and verify the reported conditions, locator and
   source. Note what the cited study cannot establish, such as a matched
   90-day comparison. A failed search is not a contradiction.
3. Approve only evidence-backed wording. Download the separate revised PDF and
   original. Check the original, change record, source attribution, unresolved
   claim, and next checks. Record where the interface required help.
4. Treat an owner or engineering walkthrough as a software/product check.
   Independent usability testing is pending. The owner can eventually give
   the same task to a researcher not involved in building ARES; do not contact
   anyone on the owner's behalf. Independent scientific sign-off is a
   separate qualified, frozen evaluation.

See [launch gates](REMAINING_ACCEPTANCE.md),
[scientific protocol](FROZEN_RELEASE_EVALUATION.md), and
[intended-host checklist](ZERO_COST_HOST_ACCEPTANCE.md).
