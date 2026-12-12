import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from .crossref import search_abstracts
from .database import now
from .source_trace import NONPRIMARY, load_trace
from . import anchored_ranker, evidence_review_reserve, protected_evidence, sample_table
from .evidence import reviewed_finding_contexts, run_claim, snapshot_reviewed_claim
from . import compression_results, curing_results, curing_tables, measurement_audit, veneer_measurements
from .collection import EvidenceCollector, draft_counterevidence, evidence_signals, follow_up
from .retrieval import hybrid_search
from . import measurement_scope, space_imaging, space_review, specialist_review, step_comparison
from .draft_review import draft_provenance, matches_draft, screen_draft_citation
from .research_gaps import evidence_next_steps
from . import research_executive
from .agents import (
    critique, extract_for_report as extract, plan, propose, propose_exposure_test, proposal_critic,
)
from uuid import uuid4
from . import claim_review, critic_clauses, rationale_ranker, study_ranker
from .local_reasoner import suggest
from .prior_art import screen_prior_art, search_prior_art
from .study_identifiers import compare_evidence
STAGES = (
    {"id": "plan", "requires": [], "tool": "plan"},
    {"id": "retrieve", "requires": ["plan"], "tool": "project_search"},
    {"id": "audit", "requires": ["retrieve"], "tool": "citation_audit"},
    {"id": "report", "requires": ["audit"], "tool": "write_report"},
)


def generate_proposals(question, citations, findings, criticism, inference_timeout):
    first_timeout = inference_timeout(90)
    inference = (
        suggest(question, citations, timeout_seconds=first_timeout)
        if first_timeout is not None else {"status": "cancelled_or_budget_exhausted", "proposals": []}
    )
    retained, rejected = [], []

    def review(candidates):
        for candidate in candidates:
            check = proposal_critic(candidate)
            if check["accepted_as_candidate"]:
                retained.append(dict(candidate, consistency_check=check))
            else:
                rejected.append({"candidate": candidate, "check": check})

    review(inference["proposals"])
    opposed = any(item["check"]["direction_check"]["status"] == "potential_opposition" for item in rejected)
    retry_timeout = inference_timeout(30) if opposed and not retained else None
    if retry_timeout is not None:
        initial = {key: value for key, value in inference.items() if key != "proposals"}
        retry = suggest(question, citations, retry_opposition=True, timeout_seconds=retry_timeout)
        review(retry["proposals"])
        inference = {**retry, "initial_attempt": initial, "retry": {
            "trigger": "potential_opposition", "attempts": 1, "scientific_validity": "unvalidated",
        }}
    exposure = propose_exposure_test(findings, criticism)
    if exposure:
        retained.append(exposure)
    return inference, retained or propose(findings, question), rejected


def summarize_evidence(comparison, findings, criticism):
    observations = comparison["observations"]
    if not observations:
        if comparison["required_conditions"]:
            return "No extracted observation stated both requested conditions. Review the cited methods or add more evidence."
        return "No substantive observation was extracted for this question."

    if comparison["required_conditions"]:
        by_span = {(finding["source_id"], finding["start_offset"]): finding for finding in findings}
        readings = []
        for item in observations:
            exposure = by_span[(item["source_id"], item["start_offset"])]["reported_exposure"]
            temperature, humidity = exposure["temperature"], exposure["relative_humidity"]
            readings.append(f"[{item['citation']}] {temperature['stage']}: "
                            f"{temperature['quote']} and {humidity['quote']}.")
        summary = " ".join(readings)
    else:
        summary = " ".join(f"[{item['citation']}] “{item['quote']}”" for item in observations)

    if len(observations) == 1:
        return summary + " Corroborating evidence is still needed."

    shown = {(item["citation"], item["quote"]) for item in observations}
    for pair in criticism["potential_disagreements"]:
        if {(pair["left"], pair["left_statement"]), (pair["right"], pair["right_statement"])} <= shown:
            return (summary + f" [{pair['left']}] and [{pair['right']}] report potentially opposing observations. "
                    "Check the study conditions before interpreting the difference.")
    return summary + " Study independence and comparability require review."


class ResearchEngine:
    def __init__(self, database, provider):
        self.database = database
        self.provider = provider
        backfill = os.environ.get('ARES_PASSAGE_BACKFILL', '0')
        if backfill not in {'0','1'}:
            raise ValueError('ARES_PASSAGE_BACKFILL must be 0 or 1')
        self.passage_backfill = backfill == '1'
        self.claim_review_policy = os.environ.get("ARES_CLAIM_REVIEW", "off")
        if self.claim_review_policy not in {"off", claim_review.POLICY}:
            raise ValueError("Unknown ARES_CLAIM_REVIEW")
        self.critic_policy = os.environ.get("ARES_EVIDENCE_CRITIC", "lexical-v1")
        if self.critic_policy not in {"lexical-v1", critic_clauses.POLICY}:
            raise ValueError("Unknown ARES_EVIDENCE_CRITIC")
        self.finding_policy = os.environ.get("ARES_FINDING_SELECTOR", study_ranker.POLICY)
        if self.finding_policy not in {rationale_ranker.BASELINE, *study_ranker.SELECTORS}:
            raise ValueError("Unknown ARES_FINDING_SELECTOR")
        configured = os.environ.get("ARES_ORCHESTRATION", "langgraph")
        if configured not in {"legacy", "langgraph"}:
            raise ValueError("Unknown ARES_ORCHESTRATION")
        if configured == "legacy":
            logging.getLogger(__name__).warning(
                "ARES_ORCHESTRATION=legacy is deprecated; running the authenticated LangGraph workflow."
            )
        self.selector = study_ranker.SELECTORS.get(self.finding_policy)
        if self.selector:
            self.selector[1]()
    def execute(self, run_id):
        dbs = self.database
        with dbs.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            claimed = db.execute("""
                UPDATE run_state SET status='running', attempts=attempts+1,lease_until=?
                WHERE run_id=? AND cancelled=0 AND attempts<3
                AND (status='queued' OR (status='running' AND lease_until<?))
                RETURNING *
            """, (time.time() + 360, run_id, time.time())).fetchone()
            if claimed is None:
                return False
            run = dict(db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())
            run_selected_claim = run_claim(db, run["project_id"], run_id)
            selected_claim = run_selected_claim if self.claim_review_policy != "off" else None
            draft = draft_provenance(db, run["project_id"], run_selected_claim["id"]) if run_selected_claim else None
            excluded_draft = draft["digest"] if draft else None
            draft_context = json.loads(run_selected_claim["fingerprint"]) if draft else {}
            sample_request = sample_table.requested_sample(run["question"]) if draft else None
            sample_table_documents = {}
            table_request = curing_tables.request(draft["quote"], draft_context) if draft else None
            control_discovery = curing_tables.control_discovery_request(draft["quote"], draft_context) if draft else None
            curing_request = curing_results.request(draft["quote"], draft_context) if draft else None
            measurement_request = measurement_audit.request(draft["quote"], draft_context) if draft else None
            compression_lookup = bool(draft and compression_results.scope(run["question"])
                                      and compression_results.material_query(run["question"]))
            archive_lookup = compression_lookup or measurement_request is not None
            specialist_domain = specialist_review.choose(draft_context)
            paired_steps = step_comparison.scoped(run["question"], draft_context) or bool(
                draft and step_comparison.scoped_draft_statement(run["question"], draft["quote"], draft_context)
            )
            population_review = bool(draft and step_comparison.needs_population_review(
                run_selected_claim["statement"], draft_context))
            imaging_target = space_imaging.target(run["question"], draft_context)
            space_case = space_review.recognized_object(draft_context.get("subject", ""))
            space_ranking = space_review.can_rank_observations(draft_context)
            crossref = bool(db.execute("SELECT 1 FROM run_crossref WHERE run_id=?", (run_id,)).fetchone())
            evidence_only = db.execute("SELECT 1 FROM evidence_only_runs WHERE run_id=?", (run_id,)).fetchone() is not None
            research_plan = plan(run["question"])
            research_plan["mode"] = "evidence_only" if evidence_only else "investigate"
            research_plan["budgets"]["crossref_searches"] = int(crossref)
            if (table_request or control_discovery) and claimed["external"]:
                research_plan["budgets"]["native_table_lookups"] = 1
            if archive_lookup and crossref and claimed["external"]:
                research_plan["budgets"]["archive_identifier_lookups"] = 1
            dbs.event(db, run_id, "plan", {"plan": research_plan, "attempt": claimed["attempts"],
                                         "mode": "deterministic", "max_sources": 10})
        try:
            deadline = time.monotonic() + research_executive.MAX_RUN_SECONDS
            def no_longer_owned():
                with dbs.connect() as check:
                    current=check.execute("SELECT * FROM run_state WHERE run_id=?",(run_id,)).fetchone()
                return (current['cancelled'] or current['status'] != 'running'
                        or current['attempts'] != claimed['attempts']
                        or current['lease_until'] <= time.time())

            def stopped():
                return time.monotonic() > deadline or no_longer_owned()

            def inference_timeout(cap):
                if stopped():
                    return None
                remaining = deadline - time.monotonic()
                return min(cap, remaining - 1) if remaining >= 2 else None

            def lock_attempt(db):
                return db.execute("""UPDATE run_state SET lease_until=lease_until
                    WHERE run_id=? AND status='running' AND cancelled=0
                    AND attempts=? AND lease_until>? RETURNING run_id""",
                    (run_id, claimed["attempts"], time.time())).fetchone() is not None

            def event(stage, payload):
                with dbs.connect() as db:
                    if lock_attempt(db):
                        dbs.event(db, run_id, stage, payload)

            def store_sources(records):
                with dbs.connect() as db:
                    if not lock_attempt(db):
                        return []
                    return [dbs.add_source(db, run["project_id"], record, "research_worker")["id"]
                            for record in records]

            use_protected_recovery = (
                self.finding_policy == protected_evidence.POLICY and evidence_only
                and run_selected_claim is None and not claimed["external"] and not imaging_target and not paired_steps
            )
            search_passages = (protected_evidence.wrapped_hybrid_search(hybrid_search)
                               if use_protected_recovery else hybrid_search)

            def retrieve_passages():
                event("retrieval_started", {})
                with dbs.connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    retrieval_question = (step_comparison.retrieval_query()
                                          if paired_steps else run["question"])
                    backfill = self.passage_backfill
                    if backfill and self.finding_policy == anchored_ranker.POLICY:
                        backfill = 'anchored-v1'
                    passages,retrieval = search_passages(dbs, db, run["project_id"], retrieval_question, diversify=True,
                                                       backfill_sparse=backfill,
                                                       **({"exclude_digest": excluded_draft, "exclude_draft_inputs": True} if excluded_draft else {}))
                    if paired_steps:
                        retrieval["query_scope"] = step_comparison.POLICY
                    if table_request and collector.resolved_table_source:
                        passages = curing_tables.recover_passage(
                            db, run["project_id"], passages, collector.resolved_table_source,
                            excluded_draft, table_request)
                    if measurement_request:
                        passages = measurement_audit.recover(
                            db, run["project_id"], passages, measurement_request,
                            resolved_source=collector.resolved_archive_source,
                        )
                    if imaging_target:
                        passages, recovered_methods = space_imaging.recover(db, passages, imaging_target)
                        if recovered_methods:
                            retrieval["imaging_methods_backfill"] = space_imaging.POLICY
                    if excluded_draft:
                        retrieval["draft_snapshot_excluded"] = True
                        retrieval["project_draft_inputs_excluded"] = True
                    citations = []
                    pdf_documents = {}
                    archive_locations = {}
                    abstract_ranges = {}
                    body_paragraphs = {}
                    paired = measurement_scope.paired_screen_request(run["question"])
                    verified_archive_sources = {}
                    verified_domain_sources = set()
                    verified_table_sources = {}
                    source_traces = {}
                    exclusions = {"same_draft": 0, "subject_unconfirmed": 0}
                    for passage in passages:
                        original = db.execute("SELECT text FROM sources WHERE id=?", (passage["source_id"],)).fetchone()[0]
                        if original[passage["start_offset"]:passage["end_offset"]] != passage["text"]:
                            raise ValueError("Citation integrity check failed")
                        citation = {
                            **{k: v for k, v in passage.items() if k != "rank"},
                            "label": f"S{len(citations) + 1}", "quote": passage["text"],
                        }
                        if draft and matches_draft(draft, citation):
                            exclusions["same_draft"] += 1
                            continue
                        if draft_context.get("subject", "").strip():
                            context = screen_draft_citation(citation, draft_context)
                            if context["subject"] != "present":
                                exclusions["subject_unconfirmed"] += 1
                                continue
                            citation["draft_context"] = context
                        if space_case:
                            citation["space_observation"] = space_review.examine(citation, draft_context)
                        if passage.get("origin") == "user_pdf":
                            source_id = passage["source_id"]
                            if source_id not in pdf_documents:
                                row = db.execute("SELECT metadata FROM documents WHERE source_id=?", (source_id,)).fetchone()
                                pdf_documents[source_id] = json.loads(row["metadata"])["locations"] if row else []
                            citation["pdf_pages"] = [
                                {"page": item["page"], "method": item["method"]}
                                for item in pdf_documents[source_id]
                                if item["start"] < passage["end_offset"] and passage["start_offset"] < item["end"]
                            ]
                        if passage.get("origin") == "crossref_abstract":
                            row = db.execute("SELECT metadata FROM documents WHERE source_id=?", (passage["source_id"],)).fetchone()
                            if row:
                                citation["attribution"] = json.loads(row["metadata"]).get("authors", [])
                        citation["source_trace"] = load_trace(
                            db, citation["source_id"], citation["origin"], citation.get("license_status"), source_traces)
                        if passage.get("origin") in {"europepmc_fulltext", "ncbi_oai_fulltext", "ncbi_bioc_fulltext"}:
                            source_id = passage["source_id"]
                            if source_id not in archive_locations:
                                row = db.execute("SELECT metadata FROM documents WHERE source_id=?", (source_id,)).fetchone()
                                try:
                                    document = json.loads(row["metadata"]) if row else {}
                                except (ValueError, TypeError):
                                    document = {}
                                if not isinstance(document, dict):
                                    document = {}
                                identity_checked = (document.get("identity_status") == "matched"
                                                    or document.get("envelope_identity") == "matched")
                                if identity_checked:
                                    if citation["source_trace"]["original_verified"]:
                                        verified_archive_sources[source_id] = original
                                        locations = document.get("locations", [])
                                        abstract_ranges[source_id] = [
                                            [loc["start"], loc["end"]] for loc in locations
                                            if str(loc.get("section", "")).lower() == "abstract"]
                                        if run_selected_claim and len(locations) <= 2000:
                                            body_paragraphs[source_id] = [
                                                [loc['start'], loc['end']] for loc in locations
                                                if loc.get('section') == 'body' and loc.get('kind') == 'p']
                                        pair_policy = (
                                            measurement_scope.BIOC_BODY_POLICY
                                            if passage["origin"] == "ncbi_bioc_fulltext"
                                            else measurement_scope.BODY_POLICY
                                        )
                                        if paired and (span := measurement_scope.body_comparison(
                                                run["question"], original, locations, policy=pair_policy)):
                                            start, end = span
                                            retrieval.setdefault("paired_body_results", []).append({
                                                "source_id": source_id, "digest": citation["digest"],
                                                "policy": pair_policy,
                                                "citation": citation["label"],
                                                "archive_sha256": document["original_sha256"],
                                                "start_offset": start, "end_offset": end,
                                                "quote": original[start:end],
                                            })
                                        if control_discovery and citation["source_trace"]["format"] == "xml":
                                            verified_table_sources[source_id] = (original, document)
                                        if specialist_domain:
                                            verified_domain_sources.add(source_id)
                                        if sample_request and citation["source_trace"]["format"] == "xml":
                                            sample_table_documents[source_id] = document
                                        if table_request and citation["source_trace"]["format"] == "xml":
                                            verified_table_sources[source_id] = (original, document)
                                archive_locations[source_id] = (
                                    [{**entry, "archived_article_sha256": document["original_sha256"]}
                                     for entry in document.get("data_locations", [])]
                                     if citation["source_trace"]["original_verified"] and passage["origin"] != "ncbi_bioc_fulltext" else [])
                            ranges = [[a, b] for a, b in abstract_ranges.get(source_id, [])
                                      if a < citation["end_offset"] and citation["start_offset"] < b]
                            paragraphs = [[a, b] for a, b in body_paragraphs.get(source_id, [])
                                          if a < citation['end_offset'] and citation['start_offset'] < b]
                            if 0 < len(paragraphs) <= 32:
                                citation['body_paragraphs'] = paragraphs
                            if ranges:
                                citation["abstract_ranges"] = ranges
                            if specialist_domain and source_id in verified_domain_sources:
                                citation["domain_archive_verified"] = True
                            if archive_locations[source_id]:
                                citation["data_locations"] = archive_locations[source_id]
                        citations.append(citation)
                if table_request:
                    citations = curing_tables.annotate(citations, table_request, verified_table_sources)
                if control_discovery:
                    control_gap = curing_tables.control_gap_action(control_discovery, citations, verified_table_sources)
                    if control_gap:
                        retrieval["control_table_gap"] = control_gap
                if curing_request:
                    citations = curing_results.annotate(citations, curing_request, verified_archive_sources)
                if draft:
                    retrieval["draft_exclusions"] = exclusions
                    if draft_context.get("subject", "").strip():
                        event("draft_context_screened", {"retained": len(citations), **exclusions})
                event("passages_loaded", {"passages": len(citations)})
                return citations, retrieval

            use_review_reserve = (
                self.finding_policy == evidence_review_reserve.POLICY and evidence_only
                and run_selected_claim is None and not claimed["external"] and not imaging_target and not paired_steps
            )
            more_quotes = []

            def extract_passages(retrieved):
                nonlocal more_quotes
                citations, _ = retrieved
                select = self.selector[0] if self.selector else extract
                if use_review_reserve:
                    ranked, more_quotes = evidence_review_reserve.select(citations, run["question"], include_review=True)
                else:
                    ranked = select(citations, run["question"])
                if space_ranking:
                    return space_review.rank_observation_findings(citations, run["question"], ranked, draft_context)
                if excluded_draft and compression_results.scope(run["question"]):
                    return compression_results.rank_findings(citations, run["question"], ranked)
                if excluded_draft and compression_results.trend_scope(run["question"]):
                    return compression_results.rank_trend_findings(citations, run["question"], ranked)
                if measurement_request:
                    return measurement_audit.rank_findings(citations, ranked)
                if curing_request:
                    return curing_results.rank_findings(citations, ranked)
                if table_request:
                    return curing_tables.rank_findings(citations, ranked)
                return ranked

            def review_findings(retrieved, findings):
                citations, retrieval = retrieved
                with dbs.connect() as db:
                    contexts = reviewed_finding_contexts(db, run["project_id"], findings)
                criticism = critique(findings, citations, contexts, compare_outcomes=self.critic_policy == critic_clauses.POLICY)
                if space_case:
                    criticism["space_observation_review"] = space_review.review(citations, None)
                return citations, retrieval, findings, criticism

            def assess_passages(retrieved=None):
                retrieved = retrieve_passages() if retrieved is None else retrieved
                return review_findings(retrieved, extract_passages(retrieved))

            collector = EvidenceCollector(
                self.provider, store_sources, event, stopped, bool(claimed["external"]),
                prefer_root_archive=bool(imaging_target),
                table_request=table_request, control_table_request=control_discovery,
                table_time=lambda: (inference_timeout(15) or 0) >= 14,
            )
            collection = collector.audit
            parallel_work = None
            def gather_evidence():
                nonlocal parallel_work
                if claimed["external"] and not stopped():
                    event("external_search_started", {"provider": "Europe PMC"})
                    timing = {}
                    question = run["question"]
                    primary_query = curing_tables.discovery_query(question) if table_request or control_discovery else question

                    if imaging_target and not (table_request or control_discovery):
                        primary_query = space_imaging.discovery_query(imaging_target)

                    def discover_primary():
                        started = perf_counter()
                        try:
                            return collector.discover(primary_query)
                        finally:
                            timing["literature_discovery"] = (started, perf_counter())

                    # Only the remote lookup is delegated. The coordinator keeps the
                    # authenticated database context and owns all storage and events.
                    if crossref:
                        event("abstract_search_started", {"provider": "Crossref"})
                    with ThreadPoolExecutor(max_workers=2 if crossref else 1) as discovery_pool:
                        discovery = discovery_pool.submit(discover_primary)
                        abstracts = discovery_pool.submit(search_abstracts, run["question"]) if crossref else None
                        started = perf_counter()
                        initial = retrieve_passages()
                        timing["project_evidence"] = (started, perf_counter())
                        preferred_doi = None
                        if abstracts is not None and archive_lookup:
                            collector.collect_abstracts(abstracts.result)
                            if compression_lookup:
                                preferred_doi = compression_results.preferred_abstract(collector.records, run["question"])
                            elif measurement_request:
                                preferred_doi = measurement_audit.preferred_abstract(
                                    collector.records, run["question"], measurement_request)
                        collector.collect("primary_evidence", primary_query,
                                          "Collect primary literature for the question.", 2,
                                          discovery=discovery.result,
                                          retain_next_root=bool(draft_context.get("subject")),
                                          preferred_doi=preferred_doi)
                        if abstracts is not None and not archive_lookup:
                            collector.collect_abstracts(abstracts.result)
                    remote_start, remote_end = timing["literature_discovery"]
                    local_start, local_end = timing["project_evidence"]
                    overlap = max(0, min(remote_end, local_end) - max(remote_start, local_start))
                    parallel_work = {
                        "literature_discovery_ms": round((remote_end - remote_start) * 1000, 2),
                        "project_evidence_ms": round((local_end - local_start) * 1000, 2),
                        "overlap_ms": round(overlap * 1000, 2),
                    }
                    event("research_branches_joined", parallel_work)
                    if no_longer_owned():
                        return None
                    new_evidence = collection["fulltext_stored"] or collection.get("abstracts_stored", 0)
                    refresh = new_evidence and not stopped()
                    return retrieve_passages() if refresh else initial
                if no_longer_owned():
                    return None
                return retrieve_passages()

            def adapt(evidence):
                citations, retrieval, findings, criticism = evidence
                before = evidence_signals(findings, citations, criticism, run["question"])
                choice = None
                if callable(getattr(self.provider, "fulltext", None)):
                    if draft_context.get("subject") and findings:
                        choice = draft_counterevidence(run["question"])
                    if choice is None:
                        choice = follow_up(run["question"], before)
                collection["adaptation"] = {"before": before}
                preferred = collector.cited_abstract_doi(citations, findings) if draft and crossref else None
                if preferred and choice is None:
                    choice = ("verify_original", run["question"], "Look for the original of a cited abstract.")
                if choice and imaging_target:
                    if choice[0] == "broaden_search":
                        choice = ("broaden_search", f'"{imaging_target}"',
                                  "Broaden instrument context without splitting the observing target.")
                    elif choice[0] == "counterevidence":
                        scoped_query = space_imaging.discovery_query(imaging_target)
                        choice = (choice[0], scoped_query + ' AND (replication OR disagreement OR "non-detection" OR comparison)',
                                  choice[2])
                if choice and not stopped():
                    collector.collect(*choice, fetch_limit=4, preferred_doi=preferred)
                    if no_longer_owned():
                        return None
                    if not stopped():
                        citations, retrieval, findings, criticism = assess_passages()
                    collection["adaptation"]["decision"] = choice[0]
                elif collector.references and not stopped():
                    event("planner_decision", {"strategy": "follow_citations",
                                              "reason": "Use the remaining full-text budget to check cited sources."})
                    collector.fetch(collector.references, 4)
                    if no_longer_owned():
                        return None
                    if not stopped():
                        citations, retrieval, findings, criticism = assess_passages()
                    collection["adaptation"]["decision"] = "follow_citations"
                else:
                    collection["adaptation"]["decision"] = "budget_exhausted" if stopped() else "no_follow_up"
                collection["adaptation"]["after"] = evidence_signals(findings, citations, criticism, run["question"])
                if before["disagreement_routes"]["review_conflict"]:
                    collection["adaptation"]["review_required"] = True
                collector.finish()
                return citations, retrieval, findings, criticism

            external = bool(claimed["external"])
            orchestration_stages = []
            def record_stage(stage):
                with dbs.connect() as db:
                    if lock_attempt(db):
                        dbs.event(db, run_id, f"workflow_{stage}", {"attempt": claimed["attempts"]})
                        orchestration_stages.append(stage)

            def publish_evidence_ready(evidence):
                citations, retrieval, findings, _ = evidence
                event("memory_retrieval", {k: v for k, v in retrieval.items() if k != "paired_body_results"})
                event("retrieve", {"passages": len(citations), "sources": len({c["source_id"] for c in citations})})
                event("audit", {"exact_spans_checked": len(citations), "tool": "citation_audit",
                                "scientific_support": "unverified"})
                # Publish only audited excerpts from the attempt that still owns the run.
                by_label = {citation["label"]: citation for citation in citations}
                samples = [
                    {"citation": finding["citation"], "source_id": finding["source_id"],
                     "title": by_label[finding["citation"]]["title"], "quote": finding["statement"],
                     "start_offset": finding["start_offset"], "end_offset": finding["end_offset"]}
                    for finding in findings[:3]
                ]
                with dbs.connect() as db:
                    if not lock_attempt(db):
                        return False
                    dbs.event(db, run_id, "evidence_ready", {
                        "attempt": claimed["attempts"], "passages": len(citations),
                        "sources": len({citation["source_id"] for citation in citations}),
                        "findings": samples,
                    })
                return True

            def screen_claim(evidence):
                citations, _, _, _ = evidence
                eligible = [c for c in citations if c.get("source_trace", {}).get("status") not in NONPRIMARY]
                screening = claim_review.screen(eligible, selected_claim["statement"], stopped,
                                                selector_policy=self.finding_policy if self.selector else rationale_ranker.POLICY,
                                                policy=self.claim_review_policy,
                                                population_review_required=population_review)
                screening["claim_id"] = selected_claim["id"]
                event("claim_screened", {"policy": screening["policy"], "status": screening["status"],
                                         "pairs_attempted": screening["attempted"]})

                return screening

            def investigate(evidence):
                citations, _, findings, criticism = evidence
                if evidence_only:
                    rejected, proposals, related_records = [], [], []
                    inference = {"status": "not_requested", "reason": "Evidence-only report requested."}
                    prior_search = {"status": "not_requested"}
                    event("hypotheses_skipped", {"reason": inference["reason"]})
                else:
                    event("reasoner_started", {"mode": "local model if configured", "network_tools": False})
                    model_context, extra = citations, None
                    if self.finding_policy == anchored_ranker.POLICY:
                        model_context, extra = anchored_ranker.reasoner_context(citations, findings)
                    inference, proposals, rejected = generate_proposals(
                        run["question"], model_context, findings, criticism, inference_timeout)
                    if extra is not None:
                        inference["context_selection"] = {
                            "policy": anchored_ranker.POLICY,
                            "citation_labels": [c["label"] for c in model_context],
                            "supplemental_citation": extra,
                        }
                    prior_search, related_records = (
                        search_prior_art(run["question"], collection, self.provider, stopped, event)
                        if proposals else ({"status": "no_proposal"}, [])
                    )
                if claimed["external"]:
                    collection["prior_art_search"] = prior_search
                from .hypothesis_review import review_proposal
                for proposal in proposals:
                    proposal["prior_art"] = screen_prior_art(
                        proposal, run["question"], citations, collector.records + related_records,
                        collection, prior_search, publication_cutoff=run["created_at"][:10])
                    proposal["design_review"] = review_proposal(proposal, citations)
                return {"inference": inference, "proposals": proposals, "rejected": rejected}

            def synthesize(evidence, discovery):
                citations, _, findings, criticism = evidence
                criticism['rejected_proposals'] = discovery["rejected"]
                comparison = compare_evidence(findings, citations, run["question"])
                summary = summarize_evidence(comparison, findings, criticism)
                return {"comparison": comparison, "summary": summary}

            from .workflow import run_evidence_workflow
            result = run_evidence_workflow(
                gather_evidence, extract_passages, review_findings, adapt, external=external,
                owned=lambda: not no_longer_owned(), record=record_stage,
                screen=screen_claim if selected_claim is not None else None,
                ready=publish_evidence_ready, discover=investigate, synthesize=synthesize,
                specialize=(lambda e: specialist_review.inspect(specialist_domain, e[0], draft_context, e[2]))
                if specialist_domain else None,
                challenge=(lambda e, result: specialist_review.challenge(result, e[0], e[2]))
                if specialist_domain else None,
                evidence_only=evidence_only,
            )
            if result is None:
                return False
            evidence = result["evidence"]
            screening = result.get("screening")
            investigation, synthesis = result["discovery"], result["synthesis"]
            citations, retrieval, findings, criticism = evidence
            inference, proposals, rejected = (investigation[k] for k in ("inference", "proposals", "rejected"))
            comparison, summary = synthesis["comparison"], synthesis["summary"]
            count = comparison["study_identifiers"]
            follow_up_evidence = (protected_evidence.follow_up(citations, run["question"], findings)
                                  if use_protected_recovery and not stopped() else None)
            sample_statement = draft["quote"] if draft else ""
            sample_cell = sample_table.review_action(
                sample_request, citations, sample_table_documents, statement=sample_statement,
                compare_control=sample_table.wants_control_comparison(run["question"], sample_statement))

            with dbs.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                # Lock and fence the final transaction against cancellation and lease recovery.
                # PostgreSQL rechecks this predicate after waiting for a concurrent updater.
                if not lock_attempt(db):
                    return False
                reviewed_claim = snapshot_reviewed_claim(db, run["project_id"], run_id)
                assessment = reviewed_claim["assessment"] if reviewed_claim else "inconclusive"
                if space_case:
                    criticism["space_observation_review"] = space_review.review(citations, reviewed_claim)
                if not evidence_only:
                    dbs.event(db,run_id,"reasoner_completed",{k:v for k,v in inference.items() if k!='proposals'})
                dbs.event(db,run_id,"extract",{"candidate_claims":len(findings),"methods":sorted({finding["method"] for finding in findings})})
                dbs.event(db,run_id,"critic",criticism)
                if not evidence_only:
                    proposal_kinds = sorted({proposal['kind'] for proposal in proposals})
                    dbs.event(db, run_id, "hypothesize", {
                        "proposals": len(proposals), "type": "follow-up candidates", "kinds": proposal_kinds,
                    })
                next_steps = evidence_next_steps(comparison, criticism, collection, reviewed_claim, citations)
                if measurement_scope.paired_screen_request(run["question"]):
                    matched = retrieval.get("paired_body_results")
                    next_steps.insert(0, {
                        "code": "verify_paired_measurements", "citations": [],
                        "observed": ("A paired measurement was located in the article body." if matched else
                                     "No unique paired measurement was verified in the article body."),
                        "action": "Check both devices in the same cohort, time window and protocol. "
                                  "Do not infer direction from an abstract or a previous study.",
                        "target": "paired daily means in the stated population",
                    })
                if population_review:
                    next_steps.insert(0, {
                        "code": "population_review_required", "citations": [],
                        "observed": "An adult device comparison cannot establish a result for children.",
                        "action": "Find an original study measuring both devices in the claimed age group. "
                                  "Check the enrollment ages and protocol before recording a direction.",
                        "target": "results from the claimed age group",
                    })
                if draft and (measurement_check := veneer_measurements.mismatch(run["question"], citations)):
                    next_steps.insert(0, measurement_check)
                if measurement_request and (row_check := measurement_audit.outcome_check(measurement_request, citations)):
                    next_steps.insert(0, row_check)
                if sample_cell:
                    next_steps.insert(0, sample_cell)
                elif sample_request:
                    next_steps.insert(0, sample_table.unresolved_action(sample_request))
                if table_request and (table_check := curing_tables.outcome_check(table_request, citations)):
                    next_steps.insert(0, table_check)
                if curing_request and (curing_check := curing_results.outcome_check(curing_request, citations)):
                    next_steps.insert(0, curing_check)
                if draft and assessment == "inconclusive" and (
                        condition := measurement_audit.unmatched_condition(draft["quote"], draft_context)):
                    next_steps.insert(0, condition)
                if space_case and assessment == "inconclusive":
                    next_steps.insert(0, space_review.needed_observation(draft_context))
                control_gap = retrieval.pop("control_table_gap", None)
                if assessment == "inconclusive" and control_gap:
                    next_steps.insert(0, control_gap)
                report = {
                    "run_id": run_id, "question": run["question"], "retrieval":retrieval, "collection": collection,
                    "reasoner":{k:v for k,v in inference.items() if k!="proposals"},"findings":findings,"critique":criticism,"hypotheses":proposals,"plan":research_plan,
                    "assessment": assessment, "calibrated": False,
                    "evidence_next_steps": next_steps,
                    "summary": summary,
                    "summary_status": ("reported measurements" if count and comparison["required_conditions"]
                                       else "quoted candidate observations" if count else "evidence coverage"),
                    "evidence_comparison": comparison,
                    "citations": citations,
                    "limitations": [
                        "Lexical retrieval establishes relevance only.",
                        "Scientific support, study independence and context compatibility require review.",
                        "Only explicitly supported open licenses are ingested as full text; other results remain metadata.",
                        "Extracted findings are candidates, not independently validated claims.",
                    ],
                    "next_steps": [
                        "Review study methods, population or material, conditions, units and measured outcomes.",
                        "Add primary evidence and actively search for counterevidence.",
                    ],
                    "created_at": now(),
                }
                if use_protected_recovery:
                    report["supplemental_finding"] = follow_up_evidence
                if use_review_reserve and more_quotes:
                    report["review_candidates"] = more_quotes
                if specialist_domain:
                    report["domain_specialist"] = result["specialist"]
                    report["domain_provenance_critic"] = result["provenance_critic"]
                revision = os.environ.get("ARES_BUILD_REVISION", "")
                report["execution"] = {
                    "revision": revision.lower() if re.fullmatch(r"[a-fA-F0-9]{40}", revision) else None,
                    "attempt": claimed["attempts"], "external_collection_requested": bool(claimed["external"]),
                    "planner_policy": "answer-coverage-follow-up-v3",
                    "finding_selection": self.finding_policy, "evidence_critic": self.critic_policy,
                    "parallel_work": parallel_work,
                }
                from .workflow import POLICY
                report["execution"]["orchestration_policy"] = POLICY
                report["execution"]["orchestration_stages"] = orchestration_stages
                executive = research_executive.finish(
                    result["planned_stages"], result["completed_stages"], external=external,
                    deadline_reached=time.monotonic() >= deadline,
                    has_citable_evidence=any(c.get("source_trace", {}).get("status") not in NONPRIMARY
                                             for c in citations),
                    assessment=assessment,
                )
                report["execution"]["research_executive"] = executive
                dbs.event(db, run_id, "research_executive_stop", {
                    "attempt": claimed["attempts"], **executive,
                })
                if space_ranking:
                    report["execution"]["finding_postprocessor"] = space_review.FINDING_POLICY
                elif excluded_draft and compression_results.scope(run["question"]):
                    report["execution"]["finding_postprocessor"] = compression_results.POLICY
                elif excluded_draft and compression_results.trend_scope(run["question"]):
                    report["execution"]["finding_postprocessor"] = compression_results.TREND_POLICY
                elif any(finding["method"] == measurement_audit.POLICY for finding in findings):
                    report["execution"]["finding_postprocessor"] = measurement_audit.POLICY
                elif any(finding["method"] == curing_tables.POLICY for finding in findings):
                    report["execution"]["finding_postprocessor"] = curing_tables.POLICY
                elif curing_request and any(c.get("curing_pair") for c in citations):
                    report["execution"]["finding_postprocessor"] = curing_results.POLICY
                if self.selector:
                    report['execution']['selector_sha256'] = self.selector[1]()[1]
                if any(f['method'] == 'context-weighted-sentence-reranker-v2' for f in findings):
                    from .retrieval import DENSE, RERANKER_MODEL
                    report['execution']['finding_reranker'] = {
                        'model': RERANKER_MODEL, 'snapshot_sha256': DENSE.reranker_artifact_hash,
                    }
                if reviewed_claim:
                    report["reviewed_claim"] = reviewed_claim
                    from . import quantity_review
                    report["execution"]["quantity_review"] = quantity_review.POLICY
                    next_steps[:0] = quantity_review.review_steps(report)
                    if screening is not None:
                        report["claim_screen"] = screening
                lines = ["# Research evidence report", "", run["question"], "",
                         f"Assessment — {assessment}", "", report["summary"], ""]
                if comparison['observations']:
                    lines += ['## Evidence across sources', '', comparison['scope'], '']
                    lines += [f"- [{item['citation']}] {item['title']}: {item['quote']}"
                              for item in comparison['observations']]
                    lines += ['']
                lines += ['## Source collection', '',
                          'Status: ' + collection['status'],
                          f"Metadata records: {collection['metadata_records']}; full texts stored: {collection['fulltext_stored']}; full texts attempted: {collection['fulltext_attempted']}",
                          collection['scope'], '']
                if 'crossref' in collection:
                    lines += [f"Crossref abstract search: {collection['crossref']['status']}; "
                              f"{collection['abstracts_stored']} licensed abstracts stored.", '']
                if 'archive_resolution' in collection:
                    resolution = collection['archive_resolution']
                    lines += [f"Full-text identifier lookup ({resolution['provider']}): "
                              f"{resolution['doi']} · {resolution.get('pmcid', resolution['status'])}.", '']
                    for attempt in resolution.get("attempts", []):
                        lines += [f"- {attempt['provider']}: {attempt['reason'].replace('_', ' ')}."]
                for error in collection['errors']:
                    identifier = f" {error['pmcid']}" if error.get('pmcid') else ''
                    lines += [f"- {error['stage']}{identifier}: {error['message']}"]
                    for attempt in error.get('attempts', []):
                        lines += [f"  - {attempt['provider']}: {attempt['reason'].replace('_', ' ')}"]
                for item in collection.get('fallbacks', []):
                    lines += [f"- {item['pmcid']} collected using a fallback provider."]
                    for attempt in item['attempts']:
                        lines += [f"  - {attempt['provider']}: {attempt['reason'].replace('_', ' ')}"]
                for item in collection.get('identity_unverified', []):
                    lines += [f"- {item['pmcid']}: article XML did not report a PMC identifier; identity needs review."]
                for entry in collection['queries']:
                    lines += [f"- Search ({entry['strategy']}): {entry['query']}"]
                    if entry.get('provider'):
                        lines += [f"  - Metadata provider: {entry['provider']}"]
                    if entry.get('fallback_used'):
                        lines += ['  - Europe PMC was unavailable or returned an invalid response; the fallback was used.']
                if collection['bounded']:
                    lines += ['Collection budget reached; the search is incomplete.']
                if collection.get('adaptation'):
                    adaptation = collection['adaptation']
                    before, after = adaptation['before'], adaptation['after']
                    lines += [
                        f"Follow-up decision: {adaptation['decision']}.",
                        f"Candidate study identifiers: {before['candidate_study_ids']} before, "
                        f"{after['candidate_study_ids']} after.",
                        f"Potential disagreements: {before['potential_disagreements']} before, "
                        f"{after['potential_disagreements']} after.",
                    ]
                    if adaptation.get('review_required'):
                        lines += ['Reviewer records disagree on study context. Resolve the review conflict before interpreting it.']
                for citation in citations:
                    lines += [f"## [{citation['label']}] {citation['title']}", "",
                              citation["quote"], "", citation["url"],
                              f"Source SHA-256 {citation['digest']}", ""]
                    if citation.get("abstract_ranges"):
                        lines += ["Includes abstract text. Verify the measurement in the article body.", ""]
                    if citation.get("origin") == "crossref_abstract":
                        lines += ["Publisher abstract via Crossref · " + citation["license_status"],
                                  ", ".join(citation.get("attribution", [])),
                                  "Excerpt from normalized abstract text.", ""]
                    if citation.get("pdf_pages"):
                        pages = ", ".join(f"{item['page']} ({item['method']})" for item in citation["pdf_pages"])
                        lines += [f"PDF pages: {pages}", ""]
                lines += ["## Extracted candidate findings", ""]+[f"- [{f['citation']}] {f['statement']}" for f in findings]
                for item in retrieval.get("paired_body_results", []):
                    lines += ["", "## Paired measurements for verification", "",
                              "Confirm the cohort and measurement protocol before drawing a conclusion.",
                              item["quote"], f"Source {item['source_id']} · characters "
                              f"{item['start_offset']}–{item['end_offset']} · original SHA-256 {item['archive_sha256']}", ""]
                if follow_up_evidence:
                    lines += ["", "## Additional candidate for verification", "",
                              f"[{follow_up_evidence['citation']}] {follow_up_evidence['statement']}",
                              "This extra quote does not replace a finding or change the assessment.", ""]
                if more_quotes:
                    lines += ["", "## Other source quotes to check", "",
                              "These quotes are review suggestions, not additional findings or verdicts.", ""]
                    lines += [f"- [{row['citation']}] {row['statement']}" for row in more_quotes] + [""]
                for finding in findings:
                    for field, value in finding['reported_exposure'].items():
                        label = field.replace('_', ' ')
                        lines += [f"- [{finding['citation']}] Reported {label}: {value['quote']} "
                                  f"(characters {value['start_offset']}–{value['end_offset']})."]
                if specialist_domain:
                    lines += ["## Domain specialist and provenance challenge", "",
                              specialist_domain.replace("_", " ").capitalize(),
                              result["specialist"]["scope"], result["provenance_critic"]["scope"], ""]
                    for specialized, challenged in zip(result["specialist"]["candidates"],
                                                       result["provenance_critic"]["candidates"], strict=True):
                        states = ", ".join(f"{key}: {state}" for key, state in specialized["checks"].items())
                        missing = ", ".join(item.replace("_", " ") for item in challenged["review_needed"])
                        lines += [f"- [{specialized['citation']}] {states}. Review needed: {missing}."]
                    lines += [""]
                lines += ["## Review decision", "", criticism["reason"],
                          f"Research stop reason: {executive['stop_reason']}.", ""]
                lines += ["## Limitations", ""] + [f"- {x}" for x in report["limitations"]]
                db.execute("INSERT OR IGNORE INTO reports VALUES(?,?,?,?)",
                           (run_id, json.dumps(report), "\n".join(lines), now()))
                db.execute("UPDATE run_state SET status='completed',lease_until=0,error=NULL WHERE run_id=?", (run_id,))
                dbs.event(db, run_id, "report", {"status": "completed", "assessment": assessment})
                dbs.audit(db, run["project_id"], "research_worker", "run_completed", {"run_id": run_id})
                from .memory_receipts import snapshot_dependencies
                memory = {
                    "question": run["question"], "findings": findings,
                    "source_ids": [c["source_id"] for c in citations],
                    "snapshot": snapshot_dependencies(citations, reviewed_claim),
                }
                db.execute("INSERT INTO research_memory VALUES(?,?,?,?,?,?,?)",
                           (str(uuid4()), run["project_id"], run_id, json.dumps(memory), "pending", None, now()))
            return True
        except Exception:
            with dbs.connect() as db:
                owned = db.execute("""UPDATE run_state SET status='failed',lease_until=0,error='Research execution failed'
                    WHERE run_id=? AND status='running' AND cancelled=0
                    AND attempts=? AND lease_until>? RETURNING run_id""",
                    (run_id, claimed['attempts'], time.time())).fetchone()
                if owned:
                    dbs.event(db, run_id, "failed", {"message": "Research execution failed"})
            raise
    def run_once(self):
        with self.database.connect() as db:
            db.execute("""
                UPDATE run_state SET status='failed',error='Retry budget exhausted'
                WHERE status='running' AND lease_until<? AND attempts>=3
            """, (time.time(),))
            row = db.execute("""
                SELECT s.run_id FROM run_state s JOIN runs r ON r.id=s.run_id WHERE cancelled=0 AND attempts<3
                AND (status='queued' OR (status='running' AND lease_until<?))
                ORDER BY r.created_at, r.id LIMIT 1
            """, (time.time(),)).fetchone()
        return self.execute(row["run_id"]) if row else False
