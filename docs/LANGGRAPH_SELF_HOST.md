# Authenticated local LangGraph workflow

All new research runs use one LangGraph workflow behind the existing API
and worker, including Docker Compose. The API authenticates the user,
checks project write access, and validates the request before creating a
queued run. The worker claims that run before executing any agent stage.
There is no direct public agent endpoint. An old
`ARES_ORCHESTRATION=legacy` setting logs a warning and uses the same graph.
Remove that setting when upgrading. To roll back the implementation, use a
previous compatible release; historical reports remain readable.

The graph runs separate gathering, extraction, critique, optional selected-claim
screening and investigation, and report synthesis. See the
[role mapping and open work](AGENT_RESPONSIBILITIES.md).
Only an external-enabled run can enter the bounded follow-up stage. Each
stage checks that the authenticated queue's worker attempt still owns the run;
the worker fences stage-completion events and final report writes to that attempt.
The graph runs inside the existing worker, not on a separate public agent server.
The report and Activity timeline list executed stages. The graph does not
represent seven specialized agents or prove the quality of any stage.
The graph explicitly disables remote tracing. No LangGraph deployment,
LangSmith account, inference API key, or external inference endpoint is used.
External source discovery remains subject to the existing per-run controls and
uses anonymous providers in this increment. Future source keys must be
optional and must not be used for model inference; application and database
credentials still protect user data.

Locally validated in cloud development: 270 backend tests passed in each
orchestration mode and 7 PostgreSQL tests were skipped in each run. A queued
LangGraph run verified report citations and replay, and the 30-paper QASPER
benchmark reproduced the prior artifact byte-for-byte. That establishes
compatibility, not better scientific answers. Other agent stages are still
outside this first graph slice.

## Deployment cost gate

Use the repository's Docker Compose API, worker, and durable Postgres design
on a suitable host. Do not provision a paid instance or time-limited database.
The [Render free terms](https://render.com/docs/free) do not establish a
production fit: free web storage is ephemeral and free Postgres expires.
[Standard runners for public GitHub Actions](https://docs.github.com/en/actions/concepts/billing-and-usage)
are appropriate for bounded verification, not hosting the user-facing
service. No permanent zero-cost host with adequate memory, durable storage,
and no trial or card requirement has been verified. No live deployment is
part of this change.
