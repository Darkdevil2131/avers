# Local LangGraph rollout

Set `ARES_ORCHESTRATION=langgraph` for the existing research worker (including
Docker Compose). The default remains `legacy` during the comparison; reverting
the environment variable rolls it back without changing the database.

The graph calls the existing, bounded collection/retrieval, quote checks,
sentence selection, and Critic, then routes external runs with an owned lease
to the existing evidence-driven follow-up. The worker still owns persistence,
tenant access, cancellation, job leases, deadlines, local model inference,
reports and replay. No second agent server or checkpoint database is needed.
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
