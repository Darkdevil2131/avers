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

GET/POST /projects lists/creates projects; GET /session identifies the caller; GET /capabilities describes calculations. Unauthorized project actions return 404 to avoid disclosing membership. Invalid authentication returns 401, conflicting idempotency 409, excessive bodies 413, invalid data 422, and request budgets 429.

GET /projects/{id}/retrieve returns passages and actual retrieval mode. GET /projects/{id}/memory lists pending/approved/rejected memories with staleness. POST /projects/{id}/memory/{memory_id}/review is owner-only. POST /projects/{id}/runs/{run_id}/feedback accepts {source_id, relevant} for a source actually cited in that report; only owners can submit learning feedback.

GET /projects/{id}/sources/{source_id}/document returns the retained original XML in base64 with its SHA-256 and normalized location mapping, when available. It is project-authorized. Original XML is immutable and subject to a per-project stored-document budget.

External collection sends the submitted question to literature services. With `external: true`, set `crossref: true` to search Crossref alongside Europe PMC. Existing API requests default to Crossref disabled. The research workspace names the services beside the opt-in. Each run makes at most one additional Crossref request, reads at most 12 records, and retains up to four abstracts with a currently effective CC BY 4.0 version-of-record license. Reports display abstract counts separately from full texts and preserve the DOI, license and deposited author names. A failed catalogue lookup is recorded in the report while the other branches can still supply evidence.
