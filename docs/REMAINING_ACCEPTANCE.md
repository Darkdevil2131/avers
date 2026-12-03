# Release acceptance update, 3 December 2026

Current reviewed base is main at 6955d928aa7601c5aa867b6011f19127840fd176, after merged PR #48. Production scientific acceptance remains open. PR #49 adds per-case evaluation artifacts and audited replay of experimental model context. The bounded-context experiment regressed on the larger cohort and is rejected by deployed configuration. Its code is retained only for reproducible evaluation; see [the measured comparison](claim-context-comparison.json).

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
