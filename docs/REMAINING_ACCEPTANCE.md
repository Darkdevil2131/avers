# Release acceptance update, 3 December 2026

## December 11 reader regression diagnostic

The [extractive coverage audit](EXTRACTIVE_EVIDENCE_COVERAGE.md) separates
unavailable source data, omitted passages, candidate filtering and ranking.
It is an additional development diagnostic, not a release test.

The [locked receipt audit](ANSWER_READER_REGRESSION_AUDIT.md) traced the
reader's first-slot loss to an unresolved section label and verified a narrow
reference veto on the exposed case without changing the live selector. The
other outcome-scope mismatch is still open. This is evidence-ranking
diagnosis on a public benchmark, not independent scientific sign-off.

## December 5 development checkpoint

| Gate | Verified on the development branch | Still open |
| --- | --- | --- |
| Whole-draft coverage | [Per-page suggestions and report counters](DRAFT_CLAIM_REVIEW.md), including two completed queued claims in a real licensed-materials review; original preserved. | Independently annotated whole-draft recall and coverage across layouts and domains; suggestions are not all claims. |
| Specialist and Critic | [Separate bounded context and provenance stages](AGENT_RESPONSIBILITIES.md), verified on real materials and observational-health reports. | Broader domain methods, verified independent corroboration and measured critic correctness. |
| Scientific accuracy | [Pinned local CPU screen, authenticated capture and export](LOCAL_SCREENING_DEVELOPMENT.md), on one real public study. Initial exact retrieval missed; a later comparison-oriented query retrieved both numerical targets. | Untouched expert-labeled cohorts and frozen release metrics across all three domains. No independent score exists. |
| ₹0 production | [Offline intended-host evidence checker](ZERO_COST_HOST_ACCEPTANCE.md) verifies the structure and consistency of future receipts without provisioning anything. | Authorized eligible host plus measured sustained generation, isolation, restore, rollback and zero charges on that same host. |

All four release gates remain open. These software and public development
runs do not authorize a public launch.

After PR #60, the [WASP-39b workflow case](WASP39B_DRAFT_CASE.md) reproduced
an approved PDF revision using a known paper. It did not test autonomous discovery
or inference. The phase work and [role map](AGENT_RESPONSIBILITIES.md) are tracked
as four distinct release gates:

1. Run and verify all research responsibilities, including actual domain-specialist
   behavior, an independent Critic, and safe cancellation/lease recovery.
2. Measure whole-draft claim coverage, find independent evidence in both directions,
   deliver lawful source artifacts where available, and export reviewed revisions.
3. Run a frozen expert-reviewed evaluation across all three launch domains. Report
   raw numerators and denominators, 85% first evidence match, 90% any match, 0.85
   contradiction macro-F1 targets, misses and abstentions separately by domain.
4. Run sustained genuine local inference, tenant isolation, backup/restore and
   rollback on the intended ₹0 host, not just disposable CI.

The [PET concrete development case](PET_DRAFT_CASE.md) improved opt-in claim recall from
1/3 to 2/3. The autonomous runs still missed both exact positive evidence targets.
The known-corpus browser diagnostic validated explicit approval and revised export
for one measured claim. No independent corroboration, frozen scientific sign-off,
or intended-host evidence was added. All four gates remain open.

## December 7 Space development checkpoint

The [Eps Ind A archive case](WEBB_ARCHIVE_POINTER_CASE.md) exercised the
authenticated draft-to-report path with a real article, including discovery
without a preloaded paper ID, an exact observing-methods quotation and the
publisher's MAST programme pointer. No observation files were downloaded
or validated. This is one development replay, not independent Space
acceptance, scored stance, or evidence of corroboration.

A later [original-FITS development replay](WEBB_FITS_PROVENANCE_CASE.md)
downloaded named open JWST products and verified which dates, filters,
programmes, and targets are in the primary headers. It rejects wrong-epoch,
reference-star, and target-acquisition files as the 2025 science product.
Automatic artifact verification in ARES and independent Space acceptance
remain open; no scientific verdict or deployment is implied.

## Real-publication reasoner development check

The [paired three-domain smoke](REAL_PUBLICATION_REASONER_SMOKE.md) runs
the local model on Space, Technology and nonclinical observational-health
cases, beside evidence-only controls. The older 30-user QASPER run used
real NLP papers. Neither case demonstrates current cross-domain inference
capacity, independently measured scientific quality, or intended-host operation.

## Four-gate checkpoint

- **Evidence selection:** on the strict 50-case public development replay,
  the default got 26 first and 31 any matches. Existing linear ranking got
  27/32 but regressed on two first matches. A shadow candidate holding the
  original first selection got 26/32 and lost one previously correct
  any-match case. No serving policy changed. See the paired comparison
  in [Report evaluation](REPORT_EVALUATION.md).
- **Whole-draft review:** the combined workspace, JSON and PDF now group
  reviewer-entered supporting and opposing relationships with source
  locators and hashes. Stale links are withheld until rerun. This is not
  automated stance classification or measured claim recall. In a licensed
  known-paper WASP-39b replay, one exact supporting span was displayed,
  no opposing link was recorded, the variability claim stayed inconclusive,
  and the original file stayed byte-identical. An empty opposition group
  does not establish that no opposing evidence exists.
- **Scientific quality:** the [frozen evaluation protocol](FROZEN_RELEASE_EVALUATION.md)
  defines blind annotation, provenance and scoring. There is no qualified
  three-domain release cohort or independent sign-off yet.
- **₹0 production:** see the [intended-host checklist](ZERO_COST_HOST_ACCEPTANCE.md).
  No eligible live host, durable recovery, or sustained inference on
  that host has been verified.

The historical numbers below describe development cohorts, not release acceptance.

Current reviewed base is main at 6955d928aa7601c5aa867b6011f19127840fd176, after merged PR #48. Production scientific acceptance remains open. PR #49 adds per-case evaluation artifacts and audited replay of experimental model context. The bounded-context experiment regressed on the larger cohort and is rejected by deployed configuration. Its code is retained only for reproducible evaluation; see [the measured comparison](claim-context-comparison.json).

PR #50 builds on merged #49 (main `acdc7640e1a8074102b3fa5725d854eca2c9c42c`). Expanded training improves first evidence matches from 24/50 to 25/50 and 8/15 to 10/15 on two development cohorts. A 30-paper full-text transfer check favors v2 over the expanded v3 model (8 versus 7 first matches, 12 versus 11 any matches), so v2 becomes the default for new runs and v3 remains optional. The previous lexical default scored 1 first match and 2 any matches in that full-text comparison. All results concern selected evidence, not scientific answer correctness. [Details and reproducible records](STUDY_RANKING.md).

| PDF requirement | Verified progress | Remaining acceptance |
| --- | --- | --- |
| Evidence selection | Versioned within-study selector tested through queued reports. Reference first rationale 24/50 and any rationale 26/50. Additional first 8/15 and any 9/15. | PDF targets of 85% first and 90% any rationale. Independent, expert-reviewed cases. |
| Critic | Offline model screens exact source sentences against selected claims, with topic checks and explicit abstention. | On merged #47, end-to-end macro-F1 is 0.3075 on the reference cohort and 0.1176 on the additional cohort. The target is 0.85. |
| Adaptive agents and hypotheses | Bounded search, counterevidence routes, title screening and reviewed proposals exist. | Broader prior-art assessment, competing explanations, expert review of proposed experiments and measured gains from adaptation. |
| Documents and reasoning | PDF text/OCR, JATS tables, exact source offsets, replay, and an audited Wilson-interval calculation exist. | General PDF table/equation interpretation, empirical dataset workflows and domain-qualified reasoning. |
| Memory | Latest comparable owner correction is used once per source in both retrieval modes. Reports snapshot applied feedback. | Independent evidence that reviewed learning improves quality across domains. |
| Product verification | Merged #47 public CI passed software, PostgreSQL isolation, backup restoration, browser 3D/2D, report downloads and real-publication screening checks. | Latest PR checks and actual host acceptance. Software checks alone cannot establish scientific validity. |
| Inference capacity | The prior QASPER workload exercised 30 real-paper questions using a pinned local model. | Sustained production-host inference and quality targets. |
| Deployment and cost | Confirmed Render workspace inspected on 2 December. It contains no ARES service and no PostgreSQL instance. This increment adds bundled CPU weights and uses public CI. | A durable host configuration satisfying the user's permanent ₹0 and no-trial rule, plus live browser, load and restoration checks. |

In the merged #47 screening run, the reference cohort missed nine of twelve annotated refutations and falsely suggested opposition for one supported pair. The additional cohort missed both annotated refutations and falsely suggested opposition for one supported pair. Eight unannotated controls received no directional suggestion after the topic check. Public unannotated controls are not established scientific negatives.

Evidence sources are [merged verification](https://github.com/Darkdevil2131/avers/actions/runs/46908628453), [merged claim-screening results](https://github.com/Darkdevil2131/avers/actions/runs/46908628541), and [the new per-case rationale comparison](study-ranker-v2.json). The ranking cohorts have already been inspected during development. Their small improvements cannot establish the full release criteria.

## Archive and provenance follow-up from main after PR #79

The [PET development case](PET_DRAFT_CASE.md#archive-lookup-and-claim-coverage-follow-up)
now offers all three annotated claims in quantitative opt-in mode on the case draft.
One of the three still needs a matched 90-day experiment. The consented source
route can resolve a discovered DOI into a licensed full-text candidate under the
existing four-document limit. The [WASP-39b provenance replay](SHARED_OBSERVATION_POINTERS.md#per-citation-critic-disclosure)
shows shared publisher pointers and unknown independence in the workspace and
combined review PDF. Zero exposures were verified as independent in that replay.

All four gates remain open. General scientific claim coverage, qualified domain
specialists and independent evidence discovery still need validation. The frozen
Space, Medicine and Technology cohort and independent adjudication are pending.
Disposable PostgreSQL backup and restore verifies software and permissions.
The intended ₹0 host, real sustained local inference, recovery, and rollback on
that host still require verification.
