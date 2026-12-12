import asyncio
import hashlib
import json
import os
import re
import secrets
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from .database import AccessDenied, StorageBudget, StorageUnavailable, Database, now
from .evidence import ClaimInput, EvidenceInput, Fingerprint, HypothesisInput, assess
from .draft_review import (DRAFT_RATIONALE, draft_excerpts, draft_review_coverage,
                           draft_table_review_regions, recover_excerpt, suggest_claims)
from .draft_packet import packet_markdown, reviewed_evidence_locators, saved_domain_checks
from .observation_provenance import compare_observation_pointers
from .draft_revision import draft_next_steps, reusable_quote, revision_candidates, revision_markdown
from .providers import EuropePMC
from .pdf_documents import DocumentError, DocumentUnavailable, parse_pdf
from .pdf_tables import select_table_cell
from .pdf_export import FONT_PATH, MAX_REPORT_CHARS, PDF_EXPORT_SLOTS, render_report
from .research import ResearchEngine
from .replay import FORMAT as REPLAY_FORMAT, MAX_BUNDLE_BYTES, MAX_SOURCE_BYTES, replay_markdown, source_references
from .retrieval import hybrid_search
from .security import BodyLimit, IngressLimit, RateLimit, read_pdf_body
from .tools import CAPABILITIES, execute
from .tools_v2 import SCIENTIFIC_TOOLS, execute_scientific_tool
from .runtime import runtime_status
from .source_artifacts import artifact_descriptor, verified_artifact
STORAGE_UNAVAILABLE_MESSAGE = "Research storage is temporarily unavailable. Please retry shortly."


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
class RunInput(BaseModel):
    question: str = Field(min_length=8, max_length=2000)
    external: bool = False
    crossref: bool = False
    mode: Literal["investigate", "evidence_only"] = "investigate"
    claim_id: str | None = Field(default=None, min_length=1, max_length=64)
class SourceInput(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    text: str = Field(min_length=1, max_length=100000)
    license_status: str = Field(min_length=1, max_length=200)
    title: str = Field(default="", max_length=500)
    study_id: str = Field(default="", max_length=500)
class DraftClaimInput(BaseModel):
    page: int = Field(ge=1, le=40)
    start_offset: int = Field(ge=0, le=250000)
    end_offset: int = Field(gt=0, le=250000)
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    fingerprint: Fingerprint | None = None
    statement: str | None = Field(default=None, min_length=8, max_length=600)
    recovered: bool = False

class DraftBatchInput(BaseModel):
    excerpts: list[DraftClaimInput] = Field(min_length=1, max_length=8)
    external: bool = False

class DraftRetryInput(BaseModel):
    external: bool = False

class DraftRevisionEdit(BaseModel):
    claim_id: str = Field(min_length=1, max_length=64)
    candidate_id: str = Field(pattern=r"^[a-f0-9]{64}$")

class DraftRevisionInput(BaseModel):
    source_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    changes: list[DraftRevisionEdit] = Field(min_length=1, max_length=8)
    follow_ups: dict[str, Annotated[str, Field(min_length=8, max_length=600)]] = Field(
        default_factory=dict, max_length=40)

class ReviewInput(BaseModel):
    status: Literal["active", "retracted", "excluded"]
    reason: str = Field(min_length=8, max_length=2000)
class MemberInput(BaseModel):
    username: str = Field(min_length=1, max_length=200)
    role: Literal["editor", "viewer"]
class FeedbackInput(BaseModel):
    source_id: str
    relevant: bool
class ToolInput(BaseModel):
    parameters: dict
def create_app(database: Path, credentials: dict[str, str], *, provider=None, auto_process=True) -> FastAPI:
    if not credentials or len(set(credentials.values())) != len(credentials):
        raise ValueError("Configure distinct credentials for named users")
    if any(not user.strip() or len(token) < 32 for user, token in credentials.items()):
        raise ValueError("Credentials require a user name and at least 32 characters")
    digests = {user: hashlib.sha256(token.encode()).digest() for user, token in credentials.items()}
    storage = Database(database)
    engine = ResearchEngine(storage, provider or EuropePMC())
    app = FastAPI(title="ARES", version="0.3.0")
    app.add_middleware(BodyLimit)
    app.add_middleware(IngressLimit)
    app.state.storage, app.state.engine = storage, engine
    limiter = RateLimit()
    @app.exception_handler(StorageBudget)
    async def storage_error(request, exc):
        return JSONResponse({"detail":str(exc)},status_code=413)
    @app.exception_handler(StorageUnavailable)
    async def unavailable_storage(request, exc):
        return JSONResponse({"detail": STORAGE_UNAVAILABLE_MESSAGE}, status_code=503,
                            headers={"Retry-After": "5"})

    @app.exception_handler(AccessDenied)
    async def access_error(request, exc):
        return JSONResponse({"detail": "Project not found or action unavailable"}, status_code=404)
    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'"
        )
        return response

    async def authenticate(authorization: str = Header(default="")):
        scheme, _, token = authorization.partition(" ")
        digest = hashlib.sha256(token.encode()).digest()
        if scheme.lower() == "bearer":
            for user, expected in digests.items():
                if secrets.compare_digest(digest, expected):
                    from .postgres import PRINCIPAL
                    PRINCIPAL.set(user)
                    return user
        raise HTTPException(401, "Valid bearer credentials required")
    def limited(user=Depends(authenticate)):
        if not limiter.allow(user):
            raise HTTPException(429, "Request budget reached; retry in one minute", headers={"Retry-After": "60"})
        return user
    def require_run(db, project_id, run_id):
        row = storage.run(db, project_id, run_id)
        if row is None:
            raise HTTPException(404, "Run not found")
        return row
    @app.get("/health")
    def health():
        try:
            with storage.connect() as db:
                db.execute("SELECT 1").fetchone()
        except Exception:
            # Driver messages can contain connection details; never return them publicly.
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok", "mode": "deterministic-research", "version": "0.3.0"}
    def get_runtime():
        try:
            status = runtime_status(storage, auto_process)
            if os.environ.get("RENDER") == "true" and hasattr(storage, "path"):
                status["storage_retention"] = "ephemeral" if not os.environ.get("RENDER_DISK_MOUNT_PATH") else "unverified"
            return status
        except Exception:
            return {"database": "unavailable", "worker": "unknown", "ready": False}

    @app.get("/ready")
    def ready():
        status = get_runtime()
        return JSONResponse({"status": "ready" if status["ready"] else "unavailable"},
                            status_code=200 if status["ready"] else 503)

    @app.get("/runtime")
    def runtime(user=Depends(authenticate)):
        return get_runtime()

    @app.get("/session")
    def session(user=Depends(authenticate)):
        revision = os.environ.get('ARES_BUILD_REVISION', '')
        revision = revision.lower() if re.fullmatch(r'[a-fA-F0-9]{40}', revision) else 'unknown'
        return {"username": user, "mode": "worker-managed" if not auto_process else "local-model-assisted" if os.environ.get("ARES_REASONER_MODEL") else "extractive", "paid_services": False,
                "build_revision": revision}
    @app.post("/projects", status_code=201)
    def create_project(body: ProjectInput, user=Depends(limited)):
        identifier = str(uuid4())
        with storage.connect() as db:
            db.execute("INSERT INTO projects VALUES(?,?,?)", (identifier, user, body.name))
            db.execute("INSERT INTO memberships VALUES(?,?,?)", (identifier, user, "owner"))
            storage.audit(db, identifier, user, "project_created", {})
        return {"id": identifier, "name": body.name, "role": "owner"}
    @app.get("/projects")
    def projects(user=Depends(authenticate)):
        with storage.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT p.id,p.name,m.role FROM projects p JOIN memberships m ON m.project_id=p.id
                WHERE m.username=? ORDER BY p.rowid DESC
            """, (user,))]
    @app.put("/projects/{project_id}/members")
    def membership(project_id: str, body: MemberInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, owner=True)
            if body.username not in credentials:
                raise HTTPException(422, "User is not configured")
            if db.execute("SELECT 1 FROM memberships WHERE project_id=? AND username=? AND role='owner'",
                          (project_id, body.username)).fetchone():
                raise HTTPException(422, "Owner role cannot be changed here")
            db.execute("INSERT INTO memberships VALUES(?,?,?) ON CONFLICT(project_id,username) DO UPDATE SET role=excluded.role",
                       (project_id, body.username, body.role))
            storage.audit(db, project_id, user, "membership_changed", body.model_dump())
        return {"status": "saved"}
    @app.delete("/projects/{project_id}/members")
    def revoke_membership(project_id: str, username: str = Query(min_length=1, max_length=200),
                          user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, owner=True)
            if username == user:
                raise HTTPException(422, "Owner membership cannot be revoked")
            removed = db.execute(
                "DELETE FROM memberships WHERE project_id=? AND username=? AND role IN ('editor','viewer') "
                "RETURNING username", (project_id, username),
            ).fetchone()
            if removed:
                storage.audit(db, project_id, user, "membership_revoked", {"username": username})
        return {"status": "revoked"}

    def lock_project_queue(db, project_id):
        if getattr(db, "is_postgres", False):
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(?,0))", (project_id,))

    def ensure_queue_space(db, project_id, jobs=1):
        pending = db.execute("SELECT count(*) FROM run_state WHERE project_id=? AND cancelled=0 "
                             "AND status IN ('queued','running')", (project_id,)).fetchone()[0]
        if pending + jobs > 20:
            raise HTTPException(429, "Project research queue is full (20 active jobs); wait or cancel a job",
                                headers={"Retry-After": "10"})

    def persist_queued_run(db, project_id, identifier, body, user, key=None):
        db.execute("INSERT INTO runs VALUES(?,?,?,?)", (identifier, project_id, body.question, now()))
        if body.mode == "evidence_only":
            db.execute("INSERT INTO evidence_only_runs(run_id) VALUES(?)", (identifier,))
        if body.crossref:
            db.execute("INSERT INTO run_crossref(run_id) VALUES(?)", (identifier,))
        if body.claim_id:
            db.execute("INSERT INTO run_claims VALUES(?,?,?)", (identifier, project_id, body.claim_id))
        db.execute("INSERT INTO run_state(run_id,status,external,request_key,project_id) VALUES(?,?,?,?,?)",
                   (identifier, "queued", int(body.external), key, project_id))
        storage.event(db, identifier, "queued", {"question": body.question, "mode": body.mode})
        storage.audit(db, project_id, user, "run_queued", {"run_id": identifier})

    @app.post("/projects/{project_id}/runs", status_code=201)
    def create_run(project_id: str, body: RunInput, tasks: BackgroundTasks,
                   user=Depends(limited), idempotency_key: str | None = Header(default=None, max_length=100)):
        if body.crossref and not body.external:
            raise HTTPException(422, "Crossref requires external literature collection")
        if idempotency_key and idempotency_key.startswith("draft-retry:"):
            raise HTTPException(422, "This idempotency key prefix is reserved")
        identifier = str(uuid4())
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            storage.authorize(db, project_id, user, write=True)
            lock_project_queue(db, project_id)
            existing = db.execute("SELECT run_id FROM run_state WHERE project_id=? AND request_key=?",
                                  (project_id, idempotency_key)).fetchone() if idempotency_key else None
            if existing:
                old = require_run(db, project_id, existing["run_id"])
                if (old["question"] != body.question or bool(old["external"]) != body.external
                        or bool(old["crossref"]) != body.crossref or old["claim_id"] != body.claim_id
                        or old["mode"] != body.mode):
                    raise HTTPException(409, "Idempotency key belongs to another request")
                return old
            if body.claim_id and not db.execute(
                "SELECT id FROM claims WHERE id=? AND project_id=?", (body.claim_id, project_id)
            ).fetchone():
                raise HTTPException(404, "Claim not found")
            ensure_queue_space(db, project_id)
            persist_queued_run(db, project_id, identifier, body, user, idempotency_key)
        if auto_process:
            tasks.add_task(engine.execute, identifier)
        return {"id": identifier, "status": "queued", "mode": body.mode, "assessment": "unverified"}
    @app.get("/projects/{project_id}/runs")
    def runs(project_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            return [dict(row) for row in db.execute("""
                SELECT r.*,s.status,s.error FROM runs r JOIN run_state s ON s.run_id=r.id
                WHERE r.project_id=? ORDER BY r.created_at DESC LIMIT 100
            """, (project_id,))]
    @app.get("/projects/{project_id}/runs/{run_id}")
    def run(project_id: str, run_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            return require_run(db, project_id, run_id)
    @app.post("/projects/{project_id}/runs/{run_id}/cancel")
    def cancel(project_id: str, run_id: str, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            state = require_run(db, project_id, run_id)
            if state["status"] in {"queued", "running"}:
                db.execute("UPDATE run_state SET cancelled=1,status='cancelled' WHERE run_id=?", (run_id,))
                storage.event(db, run_id, "cancelled", {"actor": user})
        return {"status": "cancelled" if state["status"] in {"queued", "running"} else state["status"]}
    @app.get("/projects/{project_id}/runs/{run_id}/events")
    def events(project_id: str, run_id: str, after: int = Query(default=0, ge=0), user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            require_run(db, project_id, run_id)
            rows = db.execute("SELECT * FROM run_events WHERE run_id=? AND id>? ORDER BY id LIMIT 200",
                              (run_id, after)).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]
    @app.get("/projects/{project_id}/runs/{run_id}/stream")
    def stream(project_id: str, run_id: str, request: Request, after: int = Query(default=0, ge=0),
               user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            require_run(db, project_id, run_id)
        async def generate():
            cursor = after
            for _ in range(600):
                if await request.is_disconnected():
                    return
                try:
                    # Read terminal state first so its committed final events are visible to the next query.
                    state = await run_in_threadpool(run, project_id, run_id, user)
                    batch = await run_in_threadpool(events, project_id, run_id, cursor, user)
                    for event in batch:
                        cursor = event["id"]
                        yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
                    if len(batch) == 200:
                        continue
                except StorageUnavailable:
                    yield f"event: unavailable\ndata: {json.dumps({'detail': STORAGE_UNAVAILABLE_MESSAGE})}\n\n"
                    return
                if state["status"] in {"completed", "failed", "cancelled"}:
                    yield f"event: done\ndata: {json.dumps({'status': state['status']})}\n\n"
                    return
                yield ": waiting\n\n"
                await asyncio.sleep(.5)
            yield 'event: reconnect\ndata: {}\n\n'
        return StreamingResponse(generate(), media_type="text/event-stream")
    def report_source_rows(db, project_id, citations):
        seen = set()
        for citation in citations:
            source_id = citation["source_id"]
            if source_id in seen:
                continue
            seen.add(source_id)
            row = db.execute("""
                SELECT s.license_status, d.metadata, coalesce(x.origin,'user_supplied') AS origin
                FROM sources s LEFT JOIN documents d ON d.source_id=s.id
                LEFT JOIN source_details x ON x.source_id=s.id
                WHERE s.project_id=? AND s.id=?
                """, (project_id, source_id)).fetchone()
            yield citation, row

    @app.get("/projects/{project_id}/runs/{run_id}/report")
    def report(project_id: str, run_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            require_run(db, project_id, run_id)
            result = storage.report(db, project_id, run_id)
            if result is None:
                raise HTTPException(409, "Report is not ready")
            source_manifest = []
            for citation, row in report_source_rows(db, project_id, result["citations"]):
                original = None
                if row and row["metadata"]:
                    original = artifact_descriptor(row["origin"], row["license_status"], json.loads(row["metadata"]))
                source_manifest.append({
                    "source_id": citation["source_id"], "title": citation["title"], "url": citation["url"],
                    "license_as_recorded": citation["license_status"], "origin": citation["origin"],
                    "text_sha256": citation["digest"], "original": original,
                    "review_changed": citation["source_id"] in result["outdated_sources"],
                    "citations": [c["label"] for c in result["citations"] if c["source_id"] == citation["source_id"]],
                })
            result["source_manifest"] = source_manifest
            return result
    @app.get("/projects/{project_id}/runs/{run_id}/sources/{source_id}/original")
    def download_cited_original(project_id: str, run_id: str, source_id: str, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            require_run(db, project_id, run_id)
            saved = db.execute("SELECT payload FROM reports WHERE run_id=?", (run_id,)).fetchone()
            if saved is None:
                raise HTTPException(409, "Report is not ready")
            citations = [c for c in json.loads(saved["payload"])["citations"] if c["source_id"] == source_id]
            entry = next(report_source_rows(db, project_id, citations), None)
            if entry is None or not entry[1] or not entry[1]["metadata"]:
                raise HTTPException(404, "Cited original is not available")
            row = entry[1]
            document = json.loads(row["metadata"])
            descriptor = artifact_descriptor(row["origin"], row["license_status"], document)
            if not descriptor:
                raise HTTPException(404, "No downloadable original with checked archive metadata")
            try:
                content = verified_artifact(descriptor, document)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        return Response(content, media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="ares-source.{descriptor["format"]}"',
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        })

    @app.get("/projects/{project_id}/runs/{run_id}/report.md")
    def download_report(project_id: str, run_id: str, user=Depends(authenticate)):
        result = report(project_id, run_id, user)
        return PlainTextResponse(result["markdown"], headers={"Content-Disposition": 'attachment; filename="ares-report.md"'})
    @app.get("/projects/{project_id}/runs/{run_id}/report.json")
    def download_report_json(project_id: str, run_id: str, user=Depends(authenticate)):
        result = report(project_id, run_id, user)
        return JSONResponse(result, headers={"Content-Disposition": 'attachment; filename="ares-report.json"'})
    @app.get("/projects/{project_id}/runs/{run_id}/replay.json")
    def download_replay_bundle(project_id: str, run_id: str, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            require_run(db, project_id, run_id)
            row = db.execute("SELECT payload,markdown FROM reports WHERE run_id=?", (run_id,)).fetchone()
            if row is None:
                raise HTTPException(409, "Report is not ready")
            saved_report = json.loads(row["payload"])
            ids = {item["source_id"] for item in source_references(saved_report)}
            sources, size = {}, 0
            for source_id in sorted(ids):
                source = db.execute("SELECT text,digest FROM sources WHERE project_id=? AND id=?",
                                    (project_id, source_id)).fetchone()
                if source is None:
                    raise HTTPException(409, "An archived source is unavailable")
                size += len(source["text"].encode())
                if size > MAX_SOURCE_BYTES:
                    raise HTTPException(413, "Cited source snapshots exceed the replay size limit.")
                sources[source_id] = dict(source)
        bundle = {"format": REPLAY_FORMAT, "report": saved_report, "saved_markdown": row["markdown"],
                  "sources": sources}
        try:
            replay_markdown(bundle)
        except (KeyError, ValueError) as exc:
            raise HTTPException(409, "Saved report did not pass replay verification") from exc
        response = JSONResponse(bundle, headers={"Content-Disposition": 'attachment; filename="ares-replay.json"'})
        if len(response.body) > MAX_BUNDLE_BYTES:
            raise HTTPException(413, "Encoded replay bundle exceeds the size limit.")
        return response
    @app.get("/projects/{project_id}/runs/{run_id}/report.pdf")
    def download_report_pdf(project_id: str, run_id: str, user=Depends(limited)):
        result = report(project_id, run_id, user)
        if not Path(FONT_PATH).is_file():
            raise HTTPException(503, "PDF export requires an installed DejaVu Sans font.")
        if len(result["markdown"]) > MAX_REPORT_CHARS:
            raise HTTPException(413, "This report exceeds the PDF export limit. Download Markdown instead.")
        if not PDF_EXPORT_SLOTS.acquire(blocking=False):
            raise HTTPException(503, "PDF export is busy. Try again shortly.")
        try:
            content = render_report(result["markdown"])
        finally:
            PDF_EXPORT_SLOTS.release()
        return Response(content, media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="ares-report.pdf"'})

    @app.post("/projects/{project_id}/sources/pdf", status_code=201)
    async def upload_pdf(project_id: str, request: Request,
                         license_status: str = Query(min_length=1, max_length=200),
                         title: str = Query(default="", max_length=500),
                         study_id: str = Query(default="", max_length=500), user=Depends(limited)):
        def authorize_upload():
            with storage.connect() as db:
                storage.authorize(db, project_id, user, write=True)

        await run_in_threadpool(authorize_upload)
        if request.headers.get("content-type", "").split(";")[0].lower() != "application/pdf":
            raise HTTPException(415, "Send an application/pdf document.")
        if not license_status.strip():
            raise HTTPException(422, "Provide a license or permission statement.")

        def save_pdf(raw):
            try:
                data = parse_pdf(raw, license_status.strip(), title.strip(), study_id.strip())
            except DocumentError as exc:
                raise HTTPException(422, str(exc)) from exc
            except DocumentUnavailable as exc:
                raise HTTPException(503, str(exc)) from exc
            with storage.connect() as db:
                storage.authorize(db, project_id, user, write=True)
                source = storage.add_source(db, project_id, data, user)
            return {"id": source["id"], "origin": data["origin"], "page_count": data["document"]["page_count"],
                    "blank_pages": data["document"]["blank_pages"]}

        return await run_in_threadpool(save_pdf, await read_pdf_body(request))
    @app.post("/projects/{project_id}/sources", status_code=201)
    def source(project_id: str, body: SourceInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            row = storage.add_source(db, project_id, body.model_dump(), user)
        return {**row, "origin": "user_supplied", "verification": "unverified"}
    @app.get("/projects/{project_id}/sources")
    def sources(project_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            return [dict(row) for row in db.execute("""
                SELECT s.*,coalesce(d.title,s.url) AS title,coalesce(d.origin,'user_supplied') AS origin,
                coalesce((SELECT status FROM source_reviews WHERE source_id=s.id ORDER BY id DESC LIMIT 1),'active') AS status
                FROM sources s LEFT JOIN source_details d ON d.source_id=s.id
                WHERE s.project_id=? ORDER BY s.created_at DESC LIMIT 500
            """, (project_id,))]
    @app.post("/projects/{project_id}/sources/{source_id}/review")
    def review_source(project_id: str, source_id: str, body: ReviewInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            if db.execute("SELECT 1 FROM sources WHERE id=? AND project_id=?", (source_id, project_id)).fetchone() is None:
                raise HTTPException(404, "Source not found")
            db.execute("INSERT INTO source_reviews(source_id,status,reason,actor,created_at) VALUES(?,?,?,?,?)",
                       (source_id, body.status, body.reason, user, now()))
            storage.audit(db, project_id, user, "source_reviewed", {"source_id": source_id, **body.model_dump()})
        return {"status": body.status}
    @app.get("/projects/{project_id}/search")
    def search(project_id: str, q: str = Query(min_length=1, max_length=2000), user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            return storage.search(db, project_id, q)
    @app.get("/capabilities")
    def capabilities(user=Depends(authenticate)):
        return {**CAPABILITIES, **{name: spec.metadata() for name, spec in SCIENTIFIC_TOOLS.items()}}
    @app.post("/projects/{project_id}/tools/{name}")
    def tool(project_id: str, name: str, body: ToolInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            try:
                if name in SCIENTIFIC_TOOLS:
                    result, provenance = execute_scientific_tool(name, body.parameters)
                    storage.audit(db, project_id, user, "tool_executed",
                                  {"name": name, "output": result, "provenance": provenance})
                    return {"tool": name, "result": result, "version": provenance["version"],
                            "provenance": provenance}
                result = execute(name, body.parameters)
            except (ValueError, TypeError, OverflowError) as exc:
                raise HTTPException(422, str(exc)) from exc
            storage.audit(db, project_id, user, "tool_executed", {"name": name, "input": body.parameters, "output": result})
        return {"tool": name, "result": result, "version": CAPABILITIES[name]["version"]}
    @app.get("/projects/{project_id}/audit")
    def audit(project_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, owner=True)
            return [dict(row) for row in db.execute(
                "SELECT * FROM audit_events WHERE project_id=? ORDER BY id DESC LIMIT 100", (project_id,)
            )]
    def pdf_draft_row(db, project_id, source_id):
        row = db.execute("""
            SELECT s.text, s.digest, d.metadata, x.study_id FROM sources s
            JOIN source_details x ON x.source_id=s.id
            JOIN documents d ON d.source_id=s.id
            WHERE s.project_id=? AND s.id=? AND x.origin='user_pdf'
              AND coalesce((SELECT status FROM source_reviews WHERE source_id=s.id
                            ORDER BY id DESC LIMIT 1),'active')='active'
            """, (project_id, source_id)).fetchone()
        if row is None:
            raise HTTPException(404, "Active project PDF draft not found")
        return row

    @app.get("/projects/{project_id}/sources/{source_id}/draft-excerpts")
    def list_draft_excerpts(project_id: str, source_id: str, page: int | None = Query(None, ge=1, le=40),
                            user=Depends(limited), quantitative: bool = Query(False)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            row = pdf_draft_row(db, project_id, source_id)
            metadata = json.loads(row["metadata"])
            locations = metadata["locations"]
            excerpts, truncated = draft_excerpts(row["text"], locations, page, quantitative=quantitative)
            location = next((item for item in locations if item["page"] == page), None)
            page_snapshot = ({**location, "text": row["text"][location["start"]:location["end"]],
                              "table_review_regions": draft_table_review_regions(row["text"], [location], page)}
                             if location else None)
        return {"source_digest": row["digest"], "candidates": suggest_claims(excerpts, quantitative=quantitative), "truncated": truncated,
                "blank_pages": metadata["blank_pages"], "page_snapshot": page_snapshot,
                "pages": sorted({item["page"] for item in locations}),
                "scope": "Extracted draft passages for selection, not verified claims or evidence."}

    def verify_draft_excerpt(row, body):
        if row["digest"] != body.source_digest:
            raise HTTPException(409, "Draft snapshot changed; reload the excerpts")
        locations = json.loads(row["metadata"])["locations"]
        if body.recovered:
            excerpt = recover_excerpt(row["text"], locations, body.page, body.start_offset, body.end_offset)
        else:
            candidates, _ = draft_excerpts(row["text"], locations, body.page)
            excerpt = next((c for c in candidates if (c["start_offset"], c["end_offset"])
                            == (body.start_offset, body.end_offset)), None)
            if excerpt is None:
                # Recompute the bounded opt-in page. Never trust arbitrary client offsets.
                candidate_page, _ = draft_excerpts(row["text"], locations, body.page, quantitative=True)
                excerpt = next((c for c in candidate_page if (c["start_offset"], c["end_offset"])
                                == (body.start_offset, body.end_offset)), None)
        if excerpt is None:
            raise HTTPException(422, "Select an exact draft excerpt")
        # Classification comes from the saved page, not the user's choice
        # of standard, quantitative, or manual span selection.
        table_review = excerpt.get("table_review") or any(
            region["start_offset"] < body.end_offset and body.start_offset < region["end_offset"]
            for region in draft_table_review_regions(row["text"], locations, body.page)
        )
        if table_review and (not body.statement or body.statement.split() == excerpt["quote"].split()):
            raise HTTPException(422, "Check the original table and write the specific claim to review")
        if body.statement is not None and len(body.statement.strip()) < 8:
            raise HTTPException(422, "Enter a claim with at least eight characters")
        return excerpt

    def persist_draft_claim(db, project_id, source_id, selection, excerpt, user):
        claim_id, evidence_id = str(uuid4()), str(uuid4())
        fingerprint = (selection.fingerprint or Fingerprint()).model_dump_json()
        timestamp = now()
        statement = selection.statement.strip() if selection.statement is not None else excerpt["quote"]
        db.execute("INSERT INTO claims VALUES(?,?,?,?,?,?)",
                   (claim_id, project_id, statement, fingerprint, user, timestamp))
        db.execute("INSERT INTO evidence_links VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (evidence_id, claim_id, source_id, selection.start_offset, selection.end_offset,
                    excerpt["quote"], "neutral", fingerprint, DRAFT_RATIONALE, user, timestamp))
        storage.audit(db, project_id, user, "draft_claim_recorded", {
            "claim_id": claim_id, "source_id": source_id, "source_digest": selection.source_digest,
            "page": selection.page, "start_offset": selection.start_offset, "end_offset": selection.end_offset,
            "recovered": selection.recovered,
        })
        return {"id": claim_id, "statement": statement, "assessment": "unverified"}

    @app.post("/projects/{project_id}/sources/{source_id}/draft-claims", status_code=201)
    def record_draft_claim(project_id: str, source_id: str, body: DraftClaimInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            row = pdf_draft_row(db, project_id, source_id)
            return persist_draft_claim(db, project_id, source_id, body, verify_draft_excerpt(row, body), user)

    @app.post("/projects/{project_id}/sources/{source_id}/draft-batch", status_code=201)
    def queue_draft_batch(project_id: str, source_id: str, body: DraftBatchInput,
                          tasks: BackgroundTasks, user=Depends(limited)):
        results, new_run_ids = [], []
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            storage.authorize(db, project_id, user, write=True)
            lock_project_queue(db, project_id)
            row = pdf_draft_row(db, project_id, source_id)
            offsets = {(item.start_offset, item.end_offset) for item in body.excerpts}
            if len(offsets) != len(body.excerpts):
                raise HTTPException(422, "Select each excerpt only once")
            pending = []
            for selection in body.excerpts:
                excerpt = verify_draft_excerpt(row, selection)
                identity = f"{source_id}:{row['digest']}:{selection.start_offset}:{selection.end_offset}:{int(body.external)}"
                if selection.fingerprint and selection.fingerprint != Fingerprint():
                    identity += ":" + selection.fingerprint.model_dump_json()
                if selection.statement is not None and selection.statement.strip() != excerpt["quote"]:
                    identity += ":statement:" + selection.statement.strip()
                key = "draft-batch:" + hashlib.sha256(identity.encode()).hexdigest()
                existing = db.execute("""
                    SELECT s.run_id,s.status,c.claim_id FROM run_state s JOIN run_claims c
                    ON s.run_id=c.run_id AND s.project_id=c.project_id
                    JOIN evidence_links e ON e.claim_id=c.claim_id
                    WHERE s.project_id=? AND s.request_key=? AND e.source_id=?
                      AND e.start_offset=? AND e.end_offset=? AND e.stance='neutral' AND e.rationale=?
                    """, (project_id, key, source_id, selection.start_offset, selection.end_offset,
                          DRAFT_RATIONALE)).fetchone()
                if existing:
                    results.append(dict(existing))
                    continue
                if db.execute("SELECT 1 FROM run_state WHERE project_id=? AND request_key=?",
                              (project_id, key)).fetchone():
                    raise HTTPException(409, "Draft review request key is already in use")
                pending.append((selection, excerpt, key))
            if pending:
                ensure_queue_space(db, project_id, len(pending))
            for selection, excerpt, key in pending:
                claim = persist_draft_claim(db, project_id, source_id, selection, excerpt, user)
                run_id = str(uuid4())
                request = RunInput(question=claim["statement"], mode="evidence_only", claim_id=claim["id"],
                                   external=body.external, crossref=body.external)
                persist_queued_run(db, project_id, run_id, request, user, key)
                new_run_ids.append(run_id)
                results.append({"run_id": run_id, "claim_id": claim["id"], "status": "queued"})
        if auto_process:
            for run_id in new_run_ids:
                tasks.add_task(engine.execute, run_id)
        return {"source_id": source_id, "runs": results, "jobs_created": len(new_run_ids)}

    @app.post("/projects/{project_id}/sources/{source_id}/draft-reviews/{run_id}/retry", status_code=201)
    def retry_draft_review(project_id: str, source_id: str, run_id: str, body: DraftRetryInput,
                           tasks: BackgroundTasks, user=Depends(limited)):
        key = "draft-retry:" + hashlib.sha256(run_id.encode()).hexdigest()
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            storage.authorize(db, project_id, user, write=True)
            lock_project_queue(db, project_id)
            pdf_draft_row(db, project_id, source_id)
            previous = require_run(db, project_id, run_id)
            claim_id = previous["claim_id"]
            if previous["mode"] != "evidence_only" or not claim_id or not db.execute("""
                SELECT 1 FROM evidence_links e JOIN claims c ON c.id=e.claim_id
                WHERE c.project_id=? AND e.claim_id=? AND e.source_id=? AND e.stance='neutral' AND e.rationale=?
                """, (project_id, claim_id, source_id, DRAFT_RATIONALE)).fetchone():
                raise HTTPException(404, "Draft review not found")
            if bool(previous["external"]) != body.external:
                raise HTTPException(409, "Retry must explicitly use the original external collection setting")
            existing = db.execute("SELECT run_id,status FROM run_state WHERE project_id=? AND request_key=?",
                                  (project_id, key)).fetchone()
            if existing:
                return {**dict(existing), "claim_id": claim_id}
            if previous["status"] not in {"cancelled", "failed"}:
                raise HTTPException(409, "Only cancelled or failed draft reviews can be retried")
            latest = db.execute("""
                SELECT r.id FROM runs r JOIN run_claims rc ON rc.run_id=r.id
                WHERE rc.project_id=? AND rc.claim_id=?
                ORDER BY r.created_at DESC,r.id DESC LIMIT 1
                """, (project_id, claim_id)).fetchone()
            if latest["id"] != run_id:
                raise HTTPException(409, "This draft review has a newer run; refresh the packet")
            ensure_queue_space(db, project_id)
            new_id = str(uuid4())
            request = RunInput(question=previous["question"], mode="evidence_only", claim_id=claim_id,
                               external=body.external, crossref=bool(previous["crossref"]))
            persist_queued_run(db, project_id, new_id, request, user, key)
            storage.audit(db, project_id, user, "draft_review_retried", {
                "previous_run_id": run_id, "run_id": new_id, "source_id": source_id, "claim_id": claim_id,
            })
        if auto_process:
            tasks.add_task(engine.execute, new_id)
        return {"run_id": new_id, "claim_id": claim_id, "status": "queued"}

    @app.get("/projects/{project_id}/sources/{source_id}/draft-packet")
    def draft_packet(project_id: str, source_id: str, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            return load_draft_packet(db, project_id, source_id)

    def load_draft_packet(db, project_id, source_id, *, include_review_locators=True):
        source = pdf_draft_row(db, project_id, source_id)
        metadata = json.loads(source["metadata"])
        locations = metadata["locations"]
        rows = db.execute("""
            SELECT c.id,c.statement,e.quote AS draft_quote,e.start_offset,e.end_offset,
              (SELECT rc.run_id FROM run_claims rc JOIN runs r ON r.id=rc.run_id
               WHERE rc.project_id=c.project_id AND rc.claim_id=c.id
               ORDER BY r.created_at DESC,r.id DESC LIMIT 1) AS run_id
            FROM claims c JOIN evidence_links e ON e.claim_id=c.id
            WHERE c.project_id=? AND e.source_id=? AND e.stance='neutral' AND e.rationale=?
            ORDER BY c.created_at DESC,c.id LIMIT 41
            """, (project_id, source_id, DRAFT_RATIONALE)).fetchall()
        items = []
        for row in rows[:40]:
            state = require_run(db, project_id, row["run_id"]) if row["run_id"] else None
            report = storage.report(db, project_id, row["run_id"]) if state and state["status"] == "completed" else None
            start, end = row["start_offset"], row["end_offset"]
            page = next((p["page"] for p in locations if p["start"] <= start < end <= p["end"]), None)
            entry = {"claim_id": row["id"], "statement": row["statement"], "draft_quote": row["draft_quote"], "run_id": row["run_id"],
                     "status": state["status"] if state else "not_started",
                     "location": {"page":page, "start_offset":start, "end_offset":end}}
            if state and state["mode"] == "evidence_only" and state["status"] in {"cancelled", "failed"}:
                entry["retry"] = {"external": bool(state["external"])}
            if report:
                entry["revision_candidates"] = revision_candidates(report, source["digest"], source["study_id"])
                entry["report"] = {key: report.get(key, []) for key in
                                   ("assessment", "summary", "outdated_sources",
                                    "review_links_changed")}
                entry["report"]["evidence_next_steps"] = draft_next_steps(report)
                if include_review_locators:
                    entry["report"].update(saved_domain_checks(report))
                    reviewed = reviewed_evidence_locators(report)
                    if reviewed:
                        entry["report"]["reviewed_evidence"] = reviewed
                space_decisions = report.get("critique", {}).get("space_observation_review", [])
                entry["report"]["space_observation_review"] = space_decisions
                entry["report"]["shared_observation_pointers"] = compare_observation_pointers(report["citations"])
                entry["report"]["citations"] = [
                    {
                        **{key: c[key] for key in ("label", "title", "url", "digest", "start_offset", "end_offset",
                                                  "license_status", "retrieved_at", "draft_context", "space_observation",
                                                  "data_locations", "curing_table") if key in c},
                        **({"quote": c["quote"]} if reusable_quote(c) else {}),
                    }
                    for c in report["citations"]
                ]
            items.append(entry)
        truncated = len(rows) > 40
        return {"source_id": source_id, "source_digest": source["digest"], "items": items,
                "truncated": truncated,
                "coverage": draft_review_coverage(source["text"], metadata, items, truncated)}

    @app.get("/projects/{project_id}/sources/{source_id}/draft-packet.pdf")
    def download_draft_packet(project_id: str, source_id: str, user=Depends(limited)):
        packet = draft_packet(project_id, source_id, user)
        markdown = packet_markdown(packet["items"], packet["truncated"], packet["coverage"])
        if not Path(FONT_PATH).is_file():
            raise HTTPException(503, "PDF export requires an installed DejaVu Sans font.")
        if len(markdown) > MAX_REPORT_CHARS:
            raise HTTPException(413, "Draft review exceeds the PDF export limit")
        if not PDF_EXPORT_SLOTS.acquire(blocking=False):
            raise HTTPException(503, "PDF export is busy. Try again shortly.")
        try:
            content = render_report(markdown)
        finally:
            PDF_EXPORT_SLOTS.release()
        return Response(content, media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="ares-draft-review.pdf"',
                                 "Cache-Control": "private, no-store"})

    @app.post("/projects/{project_id}/sources/{source_id}/draft-revision.pdf")
    def download_draft_revision(project_id: str, source_id: str, body: DraftRevisionInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            # The separate combined-packet display projection is not part of
            # the revision document or the existing revision digest.
            packet = load_draft_packet(db, project_id, source_id, include_review_locators=False)
            source = pdf_draft_row(db, project_id, source_id)
            if body.source_digest != source["digest"]:
                raise HTTPException(409, "Draft snapshot changed; reload the review.")
            items = {item["claim_id"]: item for item in packet["items"]}
            if len({edit.claim_id for edit in body.changes}) != len(body.changes):
                raise HTTPException(422, "Select only one change per claim.")
            selected = []
            for edit in body.changes:
                item = items.get(edit.claim_id)
                candidate = next((c for c in item.get("revision_candidates", [])
                                  if c["id"] == edit.candidate_id), None) if item else None
                if candidate is None:
                    raise HTTPException(409, "Evidence is no longer eligible. Refresh or rerun the review.")
                selected.append({**item, "candidate": candidate})
            follow_ups = {}
            for claim_id, action in body.follow_ups.items():
                item = items.get(claim_id)
                if (item is None or len(action.strip()) < 8
                        or item.get("report", {}).get("assessment") != "inconclusive"):
                    raise HTTPException(422, "Follow-up must refer to an inconclusive claim in this draft and contain at least 8 characters.")
                follow_ups[claim_id] = action.strip()
            revision_items = [{**item, "researcher_follow_up": follow_ups[item["claim_id"]]}
                              if item["claim_id"] in follow_ups else item for item in packet["items"]]
            selected = [{**item, "researcher_follow_up": follow_ups[item["claim_id"]]}
                        if item["claim_id"] in follow_ups else item for item in selected]
            metadata = json.loads(source["metadata"])
            try:
                markdown = revision_markdown(source["text"], source["digest"], metadata["locations"],
                                             metadata["page_count"], selected,
                                             review_items=revision_items, truncated=packet["truncated"])
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        if len(markdown) > MAX_REPORT_CHARS:
            raise HTTPException(413, "Draft revision exceeds the PDF export limit")
        if not Path(FONT_PATH).is_file():
            raise HTTPException(503, "PDF export requires an installed DejaVu Sans font.")
        if not PDF_EXPORT_SLOTS.acquire(blocking=False):
            raise HTTPException(503, "PDF export is busy. Try again shortly.")
        try:
            content = render_report(markdown)
        finally:
            PDF_EXPORT_SLOTS.release()
        return Response(content, media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="ares-proposed-draft.pdf"',
                                 "Cache-Control": "private, no-store"})

    @app.post("/projects/{project_id}/claims", status_code=201)
    def claim(project_id: str, body: ClaimInput, user=Depends(limited)):
        identifier = str(uuid4())
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            db.execute("INSERT INTO claims VALUES(?,?,?,?,?,?)",
                       (identifier, project_id, body.statement, body.fingerprint.model_dump_json(), user, now()))
            storage.audit(db, project_id, user, "claim_recorded", {"claim_id": identifier})
        return {"id": identifier, "assessment": "unverified"}
    @app.get("/projects/{project_id}/claims")
    def claims(project_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            return [assess(db, row) for row in db.execute(
                "SELECT * FROM claims WHERE project_id=? ORDER BY created_at DESC LIMIT 100", (project_id,)
            ).fetchall()]
    @app.post("/projects/{project_id}/claims/{claim_id}/evidence", status_code=201)
    def evidence(project_id: str, claim_id: str, body: EvidenceInput, user=Depends(limited)):
        identifier = str(uuid4())
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            claim = db.execute("SELECT * FROM claims WHERE id=? AND project_id=?", (claim_id, project_id)).fetchone()
            source = db.execute("SELECT * FROM sources WHERE id=? AND project_id=?", (body.source_id, project_id)).fetchone()
            if claim is None or source is None:
                raise HTTPException(404, "Claim or source not found")
            if body.end_offset <= body.start_offset or body.end_offset > len(source["text"]):
                raise HTTPException(422, "Offsets must identify an exact source span")
            quote = source["text"][body.start_offset:body.end_offset]
            db.execute("INSERT INTO evidence_links VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (identifier, claim_id, body.source_id, body.start_offset, body.end_offset, quote,
                        body.stance, body.fingerprint.model_dump_json(), body.rationale, user, now()))
            storage.audit(db, project_id, user, "evidence_linked", {"claim_id": claim_id, "evidence_id": identifier})
            return assess(db, claim)
    @app.post("/projects/{project_id}/hypotheses", status_code=201)
    def hypothesis(project_id: str, body: HypothesisInput, user=Depends(limited)):
        identifier, version = str(uuid4()), 1
        with storage.connect() as db:
            storage.authorize(db, project_id, user, write=True)
            if body.predecessor:
                previous = db.execute("SELECT version FROM hypotheses WHERE id=? AND project_id=?",
                                      (body.predecessor, project_id)).fetchone()
                if previous is None:
                    raise HTTPException(404, "Predecessor not found")
                version = previous["version"] + 1
            db.execute("INSERT INTO hypotheses VALUES(?,?,?,?,?,?,?,?,?)",
                       (identifier, project_id, body.statement, body.mechanism, body.falsification,
                        version, body.predecessor, user, now()))
            storage.audit(db, project_id, user, "hypothesis_proposed", {"id": identifier, "version": version})
        return {"id": identifier, "version": version, "status": "hypothesis", "experiment_executed": False}
    @app.get("/projects/{project_id}/hypotheses")
    def hypotheses(project_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            return [{**dict(row), "status": "hypothesis", "experiment_executed": False} for row in db.execute(
                "SELECT * FROM hypotheses WHERE project_id=? ORDER BY created_at DESC LIMIT 100", (project_id,)
            )]
    def load_source_document(project_id, source_id, user, *, active_only=False):
        with storage.connect() as db:
            storage.authorize(db, project_id, user)
            row = db.execute("""
                SELECT d.metadata, s.text, s.license_status, coalesce(x.origin,'user_supplied') AS origin,
                       coalesce((SELECT status FROM source_reviews WHERE source_id=s.id ORDER BY id DESC LIMIT 1),
                                'active') AS status
                FROM documents d JOIN sources s ON s.id=d.source_id
                LEFT JOIN source_details x ON x.source_id=s.id
                WHERE s.project_id=? AND s.id=?
                """, (project_id, source_id)).fetchone()
        if not row:
            raise HTTPException(404, "Original structured document not available")
        if active_only and row["status"] != "active":
            raise HTTPException(409, "Source is no longer active for evidence review")
        document = json.loads(row["metadata"])
        descriptor = artifact_descriptor(row["origin"], row["license_status"], document)
        return document, descriptor, row["text"]

    @app.get("/projects/{project_id}/sources/{source_id}/document")
    def original_document(project_id: str, source_id: str, user=Depends(limited)):
        document, descriptor, _ = load_source_document(project_id, source_id, user)
        structured = {key: value for key, value in document.items()
                      if key not in {"original_xml_base64", "original_content_base64"}}
        if descriptor:
            try:
                verified_artifact(descriptor, document)
            except ValueError:
                # Preserve inspectable metadata; never return damaged archive bytes.
                return structured
            key = "original_xml_base64" if descriptor["format"] == "xml" else "original_content_base64"
            structured[key] = document[key]
        return structured

    @app.get("/projects/{project_id}/sources/{source_id}/pdf-table-cell")
    def pdf_table_cell(project_id: str, source_id: str, page: int = Query(ge=1, le=40),
                       table: str = Query(min_length=1, max_length=20),
                       scope: str = Query(min_length=1, max_length=200),
                       row: str = Query(min_length=1, max_length=160),
                       column: str = Query(min_length=1, max_length=100), user=Depends(limited)):
        document, descriptor, text = load_source_document(project_id, source_id, user, active_only=True)
        if not descriptor or descriptor["format"] != "pdf":
            raise HTTPException(404, "Original PDF not available")
        try:
            verified_artifact(descriptor, document)
        except ValueError as exc:
            raise HTTPException(409, "Stored PDF integrity check failed") from exc
        result = select_table_cell(text, document, page=page, table=table, scope=scope, row=row, column=column)
        if result is None:
            location = next((loc for loc in document.get("locations", []) if loc["page"] == page), {})
            if location.get("method") in {"ocr", "unverified_text"}:
                payload = {"status": "inconclusive", "reason_code": "parser_uncertain",
                           "reason": "Page layout is unverified. Check the table in the original PDF."}
            else:
                payload = {"status": "inconclusive", "reason": "No unique exact table cell matched the requested scope."}
        else:
            payload = {"source_id": source_id, "source_text_sha256": hashlib.sha256(text.encode()).hexdigest(), **result}
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/projects/{project_id}/sources/{source_id}/original.pdf")
    def download_source_pdf(project_id: str, source_id: str, user=Depends(limited)):
        document, descriptor, _ = load_source_document(project_id, source_id, user)
        if not descriptor or descriptor["format"] != "pdf":
            raise HTTPException(404, "Original PDF not available")
        try:
            content = verified_artifact(descriptor, document)
        except ValueError as exc:
            raise HTTPException(409, "Stored PDF integrity check failed") from exc
        return Response(content, media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="ares-source.pdf"'})

    @app.get("/projects/{project_id}/retrieve")
    def retrieve(project_id: str, q: str = Query(min_length=3,max_length=2000), user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db,project_id,user)
            passages, details=hybrid_search(storage,db,project_id,q)
            return {"passages":passages,"retrieval":details}
    @app.post("/projects/{project_id}/runs/{run_id}/feedback")
    def feedback(project_id: str, run_id: str, body: FeedbackInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db,project_id,user,owner=True)
            require_run(db,project_id,run_id)
            report=storage.report(db,project_id,run_id)
            if not report or body.source_id not in {c['source_id'] for c in report['citations']}:
                raise HTTPException(422,"Feedback must refer to a source cited in this report")
            db.execute("INSERT INTO feedback(project_id,run_id,source_id,relevant,actor,created_at) VALUES(?,?,?,?,?,?) ON CONFLICT(project_id,run_id,source_id,actor) DO UPDATE SET relevant=excluded.relevant,created_at=excluded.created_at",(project_id,run_id,body.source_id,int(body.relevant),user,now()))
            storage.audit(db,project_id,user,"relevance_feedback",{"run_id":run_id,**body.model_dump()})
            return {"status":"saved","learning":"Future similar queries can use reviewed relevance feedback","truth_updated":False}
    @app.get("/projects/{project_id}/memory")
    def memory(project_id: str, user=Depends(authenticate)):
        with storage.connect() as db:
            storage.authorize(db,project_id,user)
            result=[]
            for row in db.execute("SELECT * FROM research_memory WHERE project_id=? ORDER BY created_at DESC LIMIT 100",(project_id,)):
                item=dict(row);item["content"]=json.loads(item["content"])
                report=storage.report(db,project_id,item["run_id"])
                item["stale"]=bool(report and (report["outdated_sources"] or report["review_links_changed"]))
                result.append(item)
            return result
    @app.post("/projects/{project_id}/memory/{memory_id}/review")
    def memory_review(project_id: str, memory_id: str, body: ReviewInput, user=Depends(limited)):
        with storage.connect() as db:
            storage.authorize(db,project_id,user,owner=True)
            row=db.execute("SELECT * FROM research_memory WHERE id=? AND project_id=?",(memory_id,project_id)).fetchone()
            if row is None:raise HTTPException(404,"Memory not found")
            report=storage.report(db,project_id,row["run_id"])
            if report is None or (body.status == 'active' and
                                  (report["outdated_sources"] or report["review_links_changed"])):
                raise HTTPException(409,"Evidence changed; run research again before approving memory")
            from .memory_receipts import snapshot_dependencies
            content = json.loads(row["content"])
            current = snapshot_dependencies(report["citations"], report.get("reviewed_claim"))
            if content.get("snapshot") is not None and content["snapshot"] != current:
                raise HTTPException(409, "Memory no longer matches its saved evidence report")
            status='approved' if body.status=='active' else 'rejected'
            changed = db.execute("""
                UPDATE research_memory SET status=?,actor=?
                WHERE id=? AND project_id=? AND status=? AND coalesce(actor, '')=? RETURNING id
            """, (status, user, memory_id, project_id, row["status"], row["actor"] or "")).fetchone()
            if changed is None:
                raise HTTPException(409, "Memory was reviewed concurrently; refresh before reviewing again")
            storage.audit(db, project_id, user, "memory_reviewed", {
                "memory_id": memory_id, "run_id": row["run_id"], "previous_status": row["status"],
                "status": status, "reason": body.reason, "snapshot": current,
                "model_weights_updated": False,
            })
            return {"status":status,"model_weights_updated":False,"snapshot_sha256":current["sha256"]}
    static = Path(__file__).parent / "static"
    if static.exists():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")
        @app.get("/", include_in_schema=False)
        def workspace():
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})
    return app
def app_factory():
    credentials = json.loads(os.environ.get("ARES_CREDENTIALS", "{}"))
    railway = bool(os.environ.get("RAILWAY_ENVIRONMENT_ID"))
    mode = os.environ.get("ARES_QUEUE_MODE", "db" if railway else "inline")
    if mode not in {"inline", "db"}:
        raise ValueError("ARES_QUEUE_MODE must be inline or db")
    if railway and mode != "db":
        raise ValueError("Railway requires ARES_QUEUE_MODE=db and a separate worker")
    database = os.environ.get("ARES_DATABASE") or os.environ.get("ARES_APP_DATABASE")
    if not database and os.environ.get("DATABASE_URL"):
        raise ValueError("Configure ARES_DATABASE with the restricted application DSN and ARES_WORKER_DATABASE for the worker")
    if not database and mode == "db":
        raise ValueError("Queued mode requires ARES_DATABASE or ARES_APP_DATABASE pointing to the worker's database")
    return create_app(database or "state/ares.db", credentials, auto_process=mode == "inline")
