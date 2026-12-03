# WASP-39b draft review

This case covers the selected-excerpt workflow from upload through a researcher-approved revision. The input is a two-page observing note written for this walkthrough and released under CC0. The note poses two claims about actual JWST observations. The evidence is the JWST Transiting Exoplanet Community Early Release Science Team’s primary paper, *Identification of carbon dioxide in an exoplanet atmosphere*, published in *Nature*, DOI 10.1038/s41586-022-05269-w, under CC BY 4.0. The check archives the exact NCBI PMC OAI response with its SHA-256. [Paper, methods, data availability and license](https://pmc.ncbi.nlm.nih.gov/articles/PMC9946830/).

| Selected claim | Result | Researcher decision |
| --- | --- | --- |
| JWST detected carbon dioxide in WASP-39b’s atmosphere | The worker surfaced the paper’s exact detection passage. The saved rerun showed `supported` after a reviewer recorded the exact supporting span and observation context. | Approve the quoted, attributed replacement. |
| Carbon dioxide absorption changes measurably between successive transits | ARES retrieved relevant passages about WASP-39b and abstained. The selected paper reports a single JWST transit observation and the one-paper corpus does not establish between-transit variation. | Keep the wording pending evidence. Compare repeat JWST NIRSpec transit spectra around 4.3 µm using a common reduction and report the uncertainties and instrument systematics. Start with the [paper’s data availability section](https://pmc.ncbi.nlm.nih.gov/articles/PMC9946830/#data-availability). |

In the live run and archive replay, the reviewer’s annotated detection sentence was the first proposed citation-backed replacement (one case, extracted source characters 1498–1664). Both claims were initially inconclusive. Topic-matched evidence was available even for the unresolved claim, so the existence of a proposed excerpt does not establish support or opposition. ARES suggested checking an independent study or dataset. The case reviewer supplied the more specific repeat-transit follow-up recorded in the run artifact. The download reflows extracted text, preserves the statements without approved changes and identifies those claims in an appendix. It includes the approved change, evidence license and source location, retrieval timestamp, run identifier and a revision SHA-256. The original upload remains independently downloadable byte for byte.

## Reproduce on a disposable PostgreSQL stack

Run from the repository root with Python 3.12, Docker, Poppler and the DejaVu Sans font. Use throwaway credentials and loopback binding. The case job uses the existing lexical retrieval and local LangGraph worker with public discovery disabled. The operator imports the primary paper by known PMCID through the existing storage method after a keyless fetch from NCBI. This makes the corpus repeatable and keeps the draft off external services. It measures selected-passage retrieval within the corpus. It does not measure discovery recall or model inference.

```sh
python -m pip install -r requirements.lock
docker run --rm -d --name ares-wasp39b-pg -p 127.0.0.1:55439:5432 \
  -e POSTGRES_PASSWORD=fixture_admin_only -e POSTGRES_DB=ares_test postgres:16
# Wait until docker exec ares-wasp39b-pg pg_isready -U postgres reports ready.
export ARES_ADMIN_DATABASE=postgresql://postgres:fixture_admin_only@127.0.0.1:55439/ares_test
python scripts/migrate_postgres.py
docker exec ares-wasp39b-pg psql -U postgres -d ares_test -v ON_ERROR_STOP=1 \
  -c "ALTER ROLE ares_app PASSWORD 'fixture_runtime_only'; ALTER ROLE ares_worker PASSWORD 'fixture_worker_only'"
export ARES_DATABASE=postgresql://ares_app:fixture_runtime_only@127.0.0.1:55439/ares_test
export ARES_WORKER_DATABASE=postgresql://ares_worker:fixture_worker_only@127.0.0.1:55439/ares_test
export ARES_CREDENTIALS='{"fixture":"ffffffffffffffffffffffffffffffffffffffff","outsider":"oooooooooooooooooooooooooooooooooooooooo"}'
export PYTHONPATH=.
```

Run the API and worker in separate shells with those exports. Leave `ARES_REASONER_MODEL` and `ARES_CLAIM_REVIEW` unset for this walkthrough.

```sh
env -u ARES_WORKER_DATABASE ARES_QUEUE_MODE=db \
  python -m uvicorn ares.api:app_factory --factory --host 127.0.0.1 --port 3000
```

```sh
ARES_ORCHESTRATION=langgraph ARES_LEXICAL_ONLY=1 python -m ares.cli worker
```

```sh
python scripts/wasp39b_draft_case.py --output /tmp/ares-wasp39b
```

For the browser check, build the UI with `(cd web && npm ci && npm run build)` before starting the API. Install `playwright==1.57.0` and use the executable path to a local Chromium.

```sh
python scripts/wasp39b_draft_case.py --output /tmp/ares-wasp39b-browser \
  --oai-record /tmp/ares-wasp39b/primary-source.xml --chromium /usr/bin/chromium
```

The output includes the original and revised PDFs, combined review PDF, primary-source XML and a JSON record with exact candidate offsets, outcomes and observed worker stages. Archive the source XML to replay without a fresh NCBI request. Repeated imports generate new project and run IDs. Use `docker stop ares-wasp39b-pg` after stopping the test API and worker.

## Requirements still open

The [repo acceptance checklist](REMAINING_ACCEPTANCE.md) records thresholds of 85% first evidence match, 90% any match, and 0.85 contradiction macro-F1. This case is one reproducible workflow check outside any scientific holdout. The original design and Development Report were not available during this case. The subsequent [design-to-code responsibility map](AGENT_RESPONSIBILITIES.md) records what was confirmed from the two documents.

The selected-excerpt API accepts an optional `fingerprint` in `draft-claims` and each `draft-batch` entry. Older requests keep their existing behavior and batch identity. A reviewer can use `POST /claims/{claim_id}/evidence` and rerun that claim to get an assessed report. Draft copies with the same recorded study identifier are excluded from reviewed assessments. The browser shows exact quotes for sources eligible under the reuse policy. Use the case script for the context-entry step, then open **Source library → Review draft claims → View or refresh combined review**, choose the supported passage and download the proposed revised PDF.

Launch still requires the seven executing responsibilities, whole-draft coverage and case-specific follow-up, independent evaluation across Space, Medicine and Technology with misses, false contradictions and abstentions reported, and sustained local inference and backup/restore on the intended host. The disposable test stack provisions no hosting and establishes no durable ₹0 deployment.

## Separate unseeded discovery probe

After the initial selected-excerpt case, a fresh disposable SQLite project ran
the following request to the authenticated project runs API. No sources were
imported and no paper identifier was submitted. Only the public astronomy
question left the test stack; no draft was uploaded in this probe.

```json
{
  "question": "Did JWST detect carbon dioxide in the atmosphere of WASP-39b?",
  "mode": "evidence_only",
  "external": true,
  "crossref": true
}
```

With opt-in LangGraph and lexical retrieval, the live run stored five Europe PMC
metadata records, four licensed Crossref abstracts and four full texts. One
Europe PMC full-text timeout recovered via the existing NCBI BioC fallback.
Collection correctly reported a partial search because the budget was reached.
The detection paper (DOI `10.1038/s41586-022-05269-w`) was the first of eight
citations, and its exact detection sentence was the first candidate finding.
Three citations concerned Earth carbon dioxide or carbon capture, showing
the search still surfaced off-topic material. The other two findings concerned
water/methane and sulfur dioxide rather than direct CO₂ support. The workflow
does not convert candidate findings into a scientific verdict.

This is one targeted, already-known-answer discovery probe, not independent
acceptance or a multi-claim evaluation. It did not discover evidence for transit
variability, test model inference, establish study independence, or verify
an intended production host. Future runs can differ with provider availability.
