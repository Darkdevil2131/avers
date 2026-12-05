# Research responsibilities and rollout

Basis: ARES–Noesis Master Research and System Design, pages 9–10 (agent definitions),
and the ARES Development Report of 2 December 2026, pages 4–5 (capabilities and workflow).
The master design names more than seven agents. The seven groups below are a release
work breakdown, not a claim that the design defines seven names or that seven
specialists already run. Deterministic tools do not count as domain experts.

| Group | Role definitions covered | Executing now | Still required |
| --- | --- | --- | --- |
| Intake and Research Executive | Intake, Executive | Authenticated queue sets permissions and limits; deterministic planning and bounded follow-up use existing worker budgets. | Typed domain/objective routing, full task selection and explicit per-task budget outcomes. |
| Source discovery | Source Broker / Spider | Opt-in provider search, licensed ingestion, project retrieval and bounded follow-up. | Blind discovery of independent Space and Technology evidence and artifact-specific reuse handling. |
| Domain evidence intelligence | Medicine, Technology/Materials, Space and Cross-Domain researchers | Deterministic evidence extraction and optional selected-claim screening. | Actual domain-specific methods and context requirements, distinct specialist output, cross-domain checks. |
| Independent evidence review | Evidence Auditor, Falsifier/Critic | Exact source span checks and separate criticism; consent-only follow-up. | Better context and study independence, explicit falsification search and measured directionality. |
| Reasoning and discovery | Reasoning Orchestrator, Hypothesis Scientist, Prior Art, Experiment Designer | Optional bounded local hypothesis inference and prior-art screening now execute inside opt-in graph; evidence-only work skips inference. | Typed tool selection and domain-specific experimental design validated by specialists; no global novelty claims. |
| Report and audit | Report/Audit | Graph runs evidence comparison and summary generation; the fenced transaction persists reports. Reviewers approve specific PDF revisions. | Whole-draft coverage, section-level reporting and original-artifact evidence delivery. |
| Scientific memory | Memory Curator | Fenced report transaction stages pending research memory; reviewed context can be reused. | Dependency/version-aware curator and held-out learning benefit. |

New completion milestones mark actual screening, optional investigation and synthesis.
They are emitted by the worker and only while its attempt owns the job. The early
`evidence_ready` event remains available before optional local inference. A completed
investigation milestone means the stage returned a result, not that a hypothesis was
accepted or even that an inference model was configured; consult the report's reasoner
status for that distinction. Final publication and memory remain atomic outside graph
nodes. New runs use LangGraph on both queued and inline processing. The
historical `legacy` setting no longer selects a separate execution path.
No migration or model/API/hosting change is required.

All four [launch gates](REMAINING_ACCEPTANCE.md) remain open. The known-paper
[WASP-39b case](WASP39B_DRAFT_CASE.md) validates workflow behavior, not autonomous
source discovery or scientific accuracy. Keep future frozen expert-reviewed acceptance
sets separate from tuning. Do not substitute disposable CI for intended-host
inference, restore, rollback or isolation tests.


## PET development trace

Intake authenticated upload and staged the selected claims. The source broker ran
bounded, opt-in discovery with the approved question only. Candidate extraction
and materials checks used existing local indexed retrieval and evidence selection;
the separate Critic and reviewer assessment preserved abstention. No optional
hypothesis inference ran for the evidence-only jobs. Report/Audit saved the
immutable evidence results and exposed the explicitly approved revision in the
known-corpus workflow. Pending memory used existing staging without demonstrating
a learning gain. The [PET case](PET_DRAFT_CASE.md) adds no validated Technology
specialist, independent Critic evaluation, inference capacity or learning result.

## Bounded domain and provenance stages

For draft claims with an explicit recognized astronomy target, ordinary materials
subject, or supported nonclinical observational-health outcome and study design,
the graph now runs a candidate domain check after any follow-up retrieval. A
separate provenance Critic then cross-checks exact cited offsets, verified open
original bytes, same-study or identical-text reuse, and shared publisher observation
pointers. Both outputs are available in report JSON and Markdown, and both stages
are fenced against a cancelled or superseded worker attempt. Other scopes do not
invoke these stages. Context flags are not scientific verdicts or expert validation.
A source not sharing any known identifier still has unverified independence.
