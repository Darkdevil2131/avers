# API contracts

The generated /openapi.json is authoritative for fields and response codes. All data endpoints require Authorization: Bearer <token>. GET /health is a minimal public API/database health response. GET /ready returns 503 when the database is unavailable or queued mode has no recent worker heartbeat. Authenticated GET /runtime returns queue connectivity and model configuration status, not proof of successful inference. POST requests use JSON.

| Resource under /projects/{project_id} | Operations |
| --- | --- |
| /sources | GET list, POST immutable source |
| /sources/{id}/review | POST active/retracted/excluded review |
| /search?q=... | GET scoped passages |
| /runs | GET history, POST question/external with optional Idempotency-Key |
| /runs/{id} | GET durable status |
| /runs/{id}/stream | GET authenticated SSE |
| /runs/{id}/report | GET saved report and current staleness |
| /runs/{id}/cancel | POST cancel |
| /claims | GET assessed claims, POST statement/fingerprint |
| /claims/{id}/evidence | POST exact offsets, stance, fingerprint, rationale |
| /hypotheses | GET history, POST versioned proposal |
| /tools/{name} | POST parameters |
| /audit | GET owner-only audit history |

Owners can revoke an editor or viewer with `DELETE /projects/{id}/members?username={member}`. A successful revoke applies to subsequent requests and records an audit event when a membership was removed. Repeated requests are safe; the owner cannot revoke their own membership. PostgreSQL deployments must rerun the administrative migration to install the owner-only row policy before enabling the endpoint.

GET/POST /projects lists/creates projects; GET /session identifies the caller; GET /capabilities describes calculations. Unauthorized project actions return 404 to avoid disclosing membership. Invalid authentication returns 401, conflicting idempotency 409, excessive bodies 413, invalid data 422, and request budgets 429.

GET /projects/{id}/retrieve returns passages and actual retrieval mode. GET /projects/{id}/memory lists pending/approved/rejected memories with staleness. POST /projects/{id}/memory/{memory_id}/review is owner-only. POST /projects/{id}/runs/{run_id}/feedback accepts {source_id, relevant} for a source actually cited in that report; only owners can submit learning feedback.

GET /projects/{id}/sources/{source_id}/document returns structured metadata, including available normalized location mappings. It includes the base64 original only for a project-uploaded PDF or approved archive artifact that passes the same identity, license, size and integrity checks as the cited-original download. Metadata remains available when original bytes are withheld. This endpoint requires project membership and shares the per-user request budget; stored documents remain subject to the per-project storage budget.

External collection sends the submitted question to literature services. With `external: true`, set `crossref: true` to search Crossref alongside Europe PMC. Existing API requests default to Crossref disabled. The research workspace names the services beside the opt-in. Each run makes at most one additional Crossref request, reads at most 12 records, and retains up to four abstracts with a currently effective CC BY 4.0 version-of-record license. Reports display abstract counts separately from full texts and preserve the DOI, license and deposited author names. A failed catalogue lookup is recorded in the report while the other branches can still supply evidence.

### Research modes and live evidence

Set `mode` on the run request to `investigate` (default, including older runs) or `evidence_only`. Both collect and audit sources, compute candidate findings, check disagreements and save an exportable report. Evidence-only skips proposal generation, inference retries and proposal prior-art screening. Reusing a request key with a different mode returns HTTP 409.

The authenticated stream publishes `evidence_ready` before proposing hypotheses. Its payload contains the worker attempt, passage and unique source counts, and up to three candidate excerpts with source IDs and exact character offsets. A new plan starts a fresh attempt. The final report contains the saved assessment. When the server rotates a long-lived stream, reconnect after the last event ID using `?after=<id>`. Completed and canceled runs drain any remaining events before the terminal frame.

`ARES_LEXICAL_ONLY=1` uses the database text index without loading embedding models or reading the entire corpus into the worker. The latest comparable owner review per source can adjust the ordering of retrieved passages. A vote cannot add a source to the candidate set or alter the assessment.
