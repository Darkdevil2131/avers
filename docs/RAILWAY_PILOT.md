# Railway pilot, after workflow verification

Railway is the first candidate for a disposable pilot, not a production
sign-off. Do not deploy the previous service or a branch automatically.
Confirm the exact reviewed code, an existing eligible workspace, the
actual plan, remaining trial allowance and expiry. No paid upgrade, card
entry, or charge is part of this pilot.

Railway documents a [one-time $5 grant for up to 30 days](https://docs.railway.com/pricing/free-trial)
on eligible new accounts. The trial ends at the time limit or when the
grant is exhausted. Services may stop and trial volumes can later be
deleted. Limited Trial outbound restrictions can prevent live evidence
collection. Check the actual workspace rather than assuming eligibility.
The pilot does not prove the CPU/RAM/storage fit for sustained local
inference. Do not put user data or the only copy of an artifact on it.

## One entry point and one workflow

| Component | Role |
| --- | --- |
| API and React build | Only browser-facing service. Set `ARES_QUEUE_MODE=db`. Authenticate and authorize project access, validate request and PDF, then persist the job. |
| LangGraph worker | No attached public domain. Run `python -m ares.cli worker`. Claims the same database queue; reports inspected stage output and fences stale attempts. No agent endpoint. |
| PostgreSQL | Private durable service. Run migrations with a separate administrator, then use restricted app and worker roles and DSNs. Do not expose Postgres or an admin DSN to the browser. |

Railway API startup defaults to database-queued mode and rejects an explicit
inline override. It also requires an explicit shared database setting, so an
unconfigured service cannot silently run agents or fall back to a local database.

Follow [deployment setup](DEPLOYMENT.md) for migrations, fencing and health
checks. Put secrets only in the authorized service settings. For the first
pilot, use the lightweight evidence-only workflow and explicitly record
the absent or unverified inference model; do not count it as the hosted
inference workload. Keep OCR available for scanned PDFs, but text-layer
PDFs do not require it.

Once the workspace and reviewed build are verified:

1. Check authenticated `/runtime` and `/ready` on the deployed host. Reject
   invalid credentials and requests without project write access.
2. Upload a real, reusable research note in a disposable project. Inspect
   its exact source passages and stage log, then approve and export a
   revised PDF. Verify the original bytes and outsider denial.
3. Check provider access from that workspace. Report source failures
   separately from unverified or contradictory claims.
4. Record usage, peak memory and run time. Rehearse a disposable restore
   and stop the pilot instead of enabling billing if trial headroom runs
   out. Sustained real local inference and durable recovery on an eligible
   intended host remain separate acceptance work.
