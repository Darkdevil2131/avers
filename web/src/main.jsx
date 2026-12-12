import DataLocations from './DataLocations';
import SourceTrace from './SourceTrace';
import DomainChecks from './DomainChecks';
import Calculations from './Calculations';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import ReviewedClaim from './ReviewedClaim';
import { createRoot } from 'react-dom/client';
import Scene from './Scene';
import {researchActivity} from './researchActivity';
import DraftReview from "./DraftReview.jsx";
import Evidence from './Evidence';
import Memory from './Memory';
import ProposalReview, {ExperimentPlan, PriorArt} from './ProposalReview';
import Workflow from './Workflow';
import BuildInfo from './BuildInfo';
import RuntimeStatus from './RuntimeStatus';
import DisagreementReview, {ReportedExposure} from './DisagreementReview';
import './style.css';
const STAGES = {
  evidence_ready: 'Checked passages available', hypotheses_skipped: 'Evidence-only report requested',
  collection_summary: 'Source collection recorded',
  reasoner_started: 'Preparing local reasoning', reasoner_completed: 'Local reasoning finished', planner_decision: 'Research strategy adjusted', queued: 'Research queued', plan: 'Research plan created',
  external_search_started: 'Searching Europe PMC',
  abstract_search_started: 'Searching Crossref for licensed abstracts',
  abstract_search_completed: 'Crossref search finished',
  spider_fetch: 'Fetching open-access document', document_ingested: 'Full text stored', document_rejected: 'Document unavailable or license rejected', memory_retrieval: 'Retrieving project evidence', extract: 'Extracting candidate findings', critic: 'Checking evidence limits', hypothesize: 'Proposing follow-up tests', external_search_completed: 'Metadata received', external_search_failed: 'Source unavailable',
  parallel_document_fetch: 'Fetching documents in parallel',
  workflow_gather_evidence: 'Evidence gathering finished',
  workflow_extract_findings: 'Candidate findings extracted',
  workflow_critique_evidence: 'Evidence critique finished',
  workflow_follow_up: 'Evidence follow-up finished',
  workflow_screen_claim: 'Selected claim screening finished',
  workflow_investigate_hypotheses: 'Hypothesis and prior-art stage finished',
  workflow_synthesize_report: 'Report synthesis finished',
  research_branches_joined: 'Project and literature searches joined',
  passages_loaded: 'Project evidence loaded',
  draft_context_screened: 'Draft subject and passage context checked',
  retrieval_started: 'Searching project evidence', retrieve: 'Project passages retrieved', audit: 'Citation spans checked',
  report: 'Report saved', failed: 'Research failed', cancelled: 'Research cancelled',
};
const TERMINAL = new Set(['completed', 'failed', 'cancelled']);
const safeLink = value => /^https?:\/\//i.test(value) ? value : undefined;
export function App() {
  const [token, setToken] = useState(''), [entry, setEntry] = useState('');
  const [user, setUser] = useState(null), [error, setError] = useState('');
  const [projects, setProjects] = useState([]), [project, setProject] = useState(null);
  const [sources, setSources] = useState([]), [runs, setRuns] = useState([]);
  const [run, setRun] = useState(null), [events, setEvents] = useState([]), [report, setReport] = useState(null);
  const [streamError, setStreamError] = useState(false), [streamAttempt, setStreamAttempt] = useState(0);
  const [question, setQuestion] = useState(''), [external, setExternal] = useState(false);
  const [mode, setMode] = useState('investigate');
  const [selectedClaim, setSelectedClaim] = useState(null);
  const [tab, setTab] = useState('research'), [modal, setModal] = useState(null), [busy, setBusy] = useState(false);
  const [reduced, setReduced] = useState(window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const activeProject = useRef(null);
  const cited = useMemo(() => new Set(report?.citations.map(c => c.source_id) || []), [report]);
  async function api(path, options = {}, auth = token) {
    const response = await fetch(path, { ...options, headers: {
      Authorization: 'Bearer ' + auth, ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers,
    } });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the form values and try again.');
    return data;
  }
  async function login(event) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const session = await api('/session', {}, entry);
      const list = await api('/projects', {}, entry);
      setToken(entry); setEntry(''); setUser(session); setProjects(list); setProject(list[0] || null);
    } catch (exc) { setError(exc.message); } finally { setBusy(false); }
  }
  async function refresh(projectId) {
    const [sourceList, runList] = await Promise.all([api('/projects/' + projectId + '/sources'), api('/projects/' + projectId + '/runs')]);
    if (activeProject.current === projectId) { setSources(sourceList); setRuns(runList); }
  }
  useEffect(() => {
    activeProject.current = project?.id || null;
    setSources([]); setRuns([]); setRun(null); setReport(null); setEvents([]); setError('');
    setSelectedClaim(null);
    if (project) refresh(project.id).catch(exc => setError(exc.message));
  }, [project?.id]);
  useEffect(() => {
    if (!run || !project) return;
    const controller = new AbortController();
    setStreamError(false);
    const projectId = project.id, runId = run.id;
    let latest = 0;
    async function load() {
      const prefix = '/projects/' + projectId + '/runs/' + runId;
      let reconnect;
      do {
        reconnect = false;
        const response = await fetch(prefix + '/stream' + (latest ? '?after=' + latest : ''), { signal: controller.signal, headers: { Authorization: 'Bearer ' + token } });
        if (!response.ok) throw new Error('Could not connect to research events.');
        const reader = response.body.getReader(), decoder = new TextDecoder();
        let buffer = '';
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          let boundary;
          while ((boundary = buffer.indexOf('\n\n')) !== -1) {
            const block = buffer.slice(0, boundary); buffer = buffer.slice(boundary + 2);
            const data = block.split('\n').find(line => line.startsWith('data: '));
            if (!data) continue;
            if (controller.signal.aborted || activeProject.current !== projectId) return;
            if (block.split('\n').includes('event: reconnect')) { reconnect = true; continue; }
            const item = JSON.parse(data.slice(6));
            if (block.split('\n').includes('event: unavailable')) throw new Error(item.detail);
            if (item.id && item.id > latest) {
              latest = item.id;
              setEvents(items => [...items, item]);
              if (item.stage === 'plan') setRun(current => current?.id === runId && current.status === 'queued' ? {...current, status: 'running'} : current);
            }
          }
        }
      } while (reconnect && !controller.signal.aborted);
      if (controller.signal.aborted || activeProject.current !== projectId) return;
      const status = await api(prefix);
      if (controller.signal.aborted || activeProject.current !== projectId) return;
      setRun(status);
      if (status.status === 'completed') {
        const savedReport = await api(prefix + '/report');
        if (controller.signal.aborted || activeProject.current !== projectId) return;
        setReport(savedReport);
      }
      await refresh(projectId);
      if (!TERMINAL.has(status.status)) throw new Error('Event connection ended. Reconnect to follow this run.');
    }
    load().catch(exc => {
      if (!controller.signal.aborted && exc.name !== 'AbortError') {
        setError(exc.message); setStreamError(true);
      }
    });
    return () => controller.abort();
  }, [run?.id, project?.id, streamAttempt]);
  async function submit(event) {
    event.preventDefault(); if (!project) return;
    setBusy(true); setError('');
    try {
      const created = await api('/projects/' + project.id + '/runs', {
        method: 'POST', headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({ question, mode, external, crossref: external, ...(selectedClaim ? {claim_id: selectedClaim.id} : {}) }),
      });
      setEvents([]); setReport(null); setRun({ ...created, question }); setTab('research');
      await refresh(project.id);
    } catch (exc) { setError(exc.message); } finally { setBusy(false); }
  }
  async function createProject(event) {
    event.preventDefault(); setBusy(true);
    const name = new FormData(event.currentTarget).get('name');
    try {
      const created = await api('/projects', { method: 'POST', body: JSON.stringify({ name }) });
      setProjects([created, ...projects]); setProject(created); setModal(null);
    } catch (exc) { setError(exc.message); } finally { setBusy(false); }
  }
  async function addSource(event) {
    event.preventDefault(); setBusy(true);
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try {
      await api('/projects/' + project.id + '/sources', { method: 'POST', body: JSON.stringify(data) });
      setModal(null); await refresh(project.id);
    } catch (exc) { setError(exc.message); } finally { setBusy(false); }
  }
  async function review(event) {
    event.preventDefault(); setBusy(true);
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try {
      await api('/projects/' + project.id + '/sources/' + modal.source.id + '/review', { method: 'POST', body: JSON.stringify(data) });
      setModal(null); await refresh(project.id);
      if (report) setReport(await api('/projects/' + project.id + '/runs/' + run.id + '/report'));
    } catch (exc) { setError(exc.message); } finally { setBusy(false); }
  }
  async function uploadPdf(event) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const file = data.get('file');
    if (file.size > 10_000_000) { setError('PDF exceeds 10 MB. Split the file and try again.'); return; }
    const query = new URLSearchParams({title: data.get('title'), license_status: data.get('license_status'), study_id: data.get('study_id')});
    setBusy(true); setError('');
    try {
      const draft = await api('/projects/' + project.id + '/sources/pdf?' + query, {
        method: 'POST', body: file, headers: {'Content-Type': 'application/pdf'},
      });
      setModal({type:'draft',source:{...draft,title:query.get('title')||'Uploaded research PDF'}});
      await refresh(project.id);
    } catch (exc) { setError(exc.message); } finally { setBusy(false); }
  }
  function saveDownload(blob, filename) {
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = filename; link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  async function downloadFile(path, filename, body) {
    try {
      const response = await fetch('/projects/' + project.id + path, {
        ...(body ? {method: 'POST', body: JSON.stringify(body)} : {}),
        headers: {Authorization: 'Bearer ' + token, ...(body ? {'Content-Type': 'application/json'} : {})},
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Download failed.');
      }
      saveDownload(await response.blob(), filename);
    } catch (exc) {
      if (body) throw exc;
      setError(exc.message);
    }
  }
  function download() {
    saveDownload(new Blob([report.markdown], {type: 'text/markdown'}), 'ares-report.md');
  }
  useEffect(() => {
    if (user && !modal) return;
    const previous = document.activeElement;
    const dialog = document.querySelector('.overlay .modal');
    const focusable = () => [...(dialog?.querySelectorAll('button:not(:disabled),input,select,textarea,a[href]') || [])];
    focusable()[0]?.focus();
    function keys(event) {
      if (event.key === 'Escape' && user) setModal(null);
      if (event.key === 'Tab') {
        const list = focusable(), index = list.indexOf(document.activeElement);
        if (event.shiftKey && index <= 0) { event.preventDefault(); list.at(-1)?.focus(); }
        else if (!event.shiftKey && index === list.length - 1) { event.preventDefault(); list[0]?.focus(); }
      }
    }
    document.addEventListener('keydown', keys);
    return () => { document.removeEventListener('keydown', keys); previous?.focus(); };
  }, [modal?.type, !!user]);
  const selectedEvent = events.at(-1);
  const preview = events.findLast(event => event.stage === 'evidence_ready' || event.stage === 'plan');
  const running = run && !TERMINAL.has(run.status);
  const activeBranches = useMemo(() => researchActivity(events, running), [events, running]);
  return <div className="app">
    <aside className="app-sidebar" inert={!user || !!modal}>
      <div className="brand"><div className="brand-mark">A</div><div>ARES<small>Scientific intelligence</small></div></div>
      <div className="sidebar-label">WORKSPACE</div>
      <button className="project-select" onClick={() => setModal({ type: 'projects' })} disabled={!user}>
        <span className="folder">▱</span><span>{project?.name || 'Choose a project'}</span><span>⌄</span>
      </button>
      <nav aria-label="Workspace navigation">
        <button disabled={!project} className={tab === 'memory' ? 'active' : ''} onClick={() => setTab('memory')}>▣ Research memory</button>
        <button disabled={!project} className={tab === 'evidence' ? 'active' : ''} onClick={() => setTab('evidence')}>◇ Evidence review</button>
        <button className={tab === 'research' ? 'active' : ''} onClick={() => setTab('research')}><span>◎</span> Research</button>
        <button className={tab === 'sources' ? 'active' : ''} onClick={() => setTab('sources')}><span>▤</span> Source library <b>{sources.length}</b></button>
        <button disabled={!project} onClick={() => setModal({ type: 'tool' })}><span>∑</span> Calculations</button>
      </nav>
      <div className="sidebar-label history-label">RESEARCH HISTORY</div>
      <div className="history">{runs.length ? runs.map(item => <button key={item.id} className={run?.id === item.id ? 'selected' : ''} onClick={() => { if (run?.id !== item.id) { setEvents([]); setReport(null); setRun(item); } setTab('research'); }}>
        <i className={'dot ' + item.status}/><span>{item.question}</span>
      </button>) : <p>Saved research will appear here.</p>}</div>
      <div className="sidebar-bottom"><span className="avatar">{user?.username.slice(0, 1).toUpperCase() || 'A'}</span><div>{user?.username || 'Private workspace'}<small>Evidence stays reviewable</small></div>{user && <button aria-label="Sign out" onClick={() => location.reload()}>↪</button>}</div>
    </aside>
    <main inert={!user || !!modal}>
      {user && <RuntimeStatus token={token}/>}
      <header><span>Workspace <span className="slash">/</span> {project?.name || 'Research'}</span><div className="header-right"><span className="status-light"/> {user?.mode || 'Research workspace'} <button className="quiet" onClick={() => setReduced(!reduced)} aria-pressed={reduced}>2D view</button></div></header>
      {user && !modal && error && <div className="error" role="alert">{error}<button onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}
      {streamError && run && <button className="secondary" onClick={() => {
        setError(''); setStreamError(false); setEvents([]); setStreamAttempt(value => value + 1);
      }}>Reconnect to run</button>}
      <div className="main-content">
        <div className="page-title"><div><p className="eyebrow">EVIDENCE FIRST</p><h1>{tab === 'research' ? 'Research, with a record.' : tab === 'memory' ? 'Keep research reviewable.' : tab === 'evidence' ? 'Review the scientific context.' : 'Your research sources.'}</h1><p>{tab === 'research' ? 'Define a hypothesis. Collect evidence. Inspect every decision.' : 'Versioned source text, provenance, and review status in one place.'}</p></div><button className="secondary" disabled={!project || project.role === 'viewer'} onClick={() => setModal({ type: 'source' })}>＋ Add source</button></div>

        {tab === 'research' ? <>
          <section className="map-card">
            <div className="map-top"><span><i className="status-light"/>{running ? STAGES[selectedEvent?.stage] || 'Waiting for worker' : 'Research activity'}</span><span>{sources.length} stored sources · {report?.citations.length || 0} cited passages</span></div>
            <Scene sources={sources} cited={cited} reduced={reduced} activity={activeBranches}/>
            <div className="map-bottom"><span>PROJECT KNOWLEDGE</span><span className="legend"><i/> Stored source <i className="lime"/> Cited in this report</span></div>
          </section>
          <form className="question-box" onSubmit={submit}>
            <label htmlFor="question">What would you like to investigate?</label>
            <textarea id="question" value={question} onChange={event => setQuestion(event.target.value)} minLength={8} maxLength={2000} required placeholder="How does humidity affect the stability of protective coatings?" rows={2}/>
            <fieldset className="research-mode">
              <legend>Report type</legend>
              <label><input type="radio" name="run-mode" checked={mode === 'investigate'} onChange={() => setMode('investigate')}/><span><strong>Full investigation</strong><small>Review evidence and propose follow-up tests.</small></span></label>
              <label><input type="radio" name="run-mode" checked={mode === 'evidence_only'} onChange={() => setMode('evidence_only')}/><span><strong>Evidence only</strong><small>Collect sources, check quotations and export findings.</small></span></label>
            </fieldset>
            {selectedClaim && <p>Assessing reviewed claim: {selectedClaim.statement} <button type="button" className="quiet" onClick={() => setSelectedClaim(null)}>Clear selection</button></p>}
            <div className="question-actions"><label className="checkbox"><input type="checkbox" checked={external} onChange={event => setExternal(event.target.checked)}/> Search Europe PMC, NCBI PMC and Crossref with this question</label><button className="primary" disabled={!project || busy || project.role === 'viewer'}>Start research <span>↗</span></button></div>
          </form>
          <Workflow events={events} run={run}/>
          <div className="results-grid">
            <section className="report-panel">
              <div className="section-heading"><h2>Evidence report</h2>{report && <div><button className="quiet" onClick={download}>Download Markdown</button><button className="quiet" onClick={() => downloadFile('/runs/' + run.id + '/report.pdf', 'ares-report.pdf')}>Download PDF</button><button className="quiet" onClick={() => downloadFile('/runs/' + run.id + '/report.json', 'ares-report.json')}>Download JSON</button><button className="quiet" onClick={() => downloadFile('/runs/' + run.id + '/replay.json', 'ares-replay.json')}>Download replay bundle</button></div>}</div>
              {report ? <>
                <div className="assessment"><span className="assessment-badge">{report.assessment || 'inconclusive'}</span><span>{report.reviewed_claim ? 'Reviewed claim assessment at run time' : 'Scientific assessment requires review'}</span></div>
                {report.outdated_sources.length > 0 && <p className="warning">Source reviews have changed since this report was saved. Start a new run to refresh the evidence.</p>}
                {report.review_links_changed && <p className="warning">Reviewed evidence was added after this assessment. Start a new run to include it.</p>}
                <h3>{report.question}</h3>{report.summary_status && <small>{report.summary_status}</small>}<p>{report.summary}</p>{report.reasoner && <p>Local reasoning: {report.reasoner.status}{report.reasoner.reason ? ' — ' + report.reasoner.reason : ''}</p>}{report.reasoner?.retry && <p>One model correction attempt followed a potential opposition. The result requires scientific review.</p>}
                {report.execution?.finding_selection && <details><summary>Evidence selection method</summary>
                  <p>{report.execution.finding_selection === 'scifact-linear-v1' ? 'Experimental sentence ranker trained on annotated scientific abstracts.' : 'Recorded selection policy'} <code>{report.execution.finding_selection}</code></p>
                  {report.execution.selector_sha256 && <p>Model SHA-256 <code>{report.execution.selector_sha256}</code></p>}
                </details>}
                {report.reviewed_claim && <ReviewedClaim claim={report.reviewed_claim} screen={report.claim_screen}/>}
                {report.evidence_comparison?.observations.length > 0 && <section aria-label="Evidence across sources">
                  <h3>Evidence across sources</h3>
                  <p>{report.evidence_comparison.scope}</p>
                  {report.evidence_comparison.observations.map(item => <article className="citation" key={item.citation}>
                    <a href={'#passage-' + item.citation}>[{item.citation}] {item.title}</a>
                    <blockquote>{item.quote}</blockquote>
                  </article>)}
                </section>}
                {report.retrieval && <p className="warning">Retrieval: {report.retrieval.mode} · {report.retrieval.dense_available ? 'Dense embeddings + keyword search' : report.retrieval.reason || 'No indexed passages'}</p>}
                {!report.outdated_sources?.length && !report.review_links_changed && report.retrieval?.paired_body_results?.length > 0 &&
                  <section aria-label="Paired measurements for verification">
                    <h3>Paired measurements for verification</h3>
                    <p>Exact article text, not a verdict. Check that the cohort, timing and measurement protocol match your claim.</p>
                    {report.retrieval.paired_body_results.map(item => <article className="citation" key={item.source_id}>
                      <a href={'#passage-' + item.citation}>[{item.citation}] Source record</a>
                      <blockquote>{item.quote}</blockquote>
                      <small>Characters {item.start_offset}–{item.end_offset} · original SHA-256 <code>{item.archive_sha256}</code></small>
                    </article>)}
                  </section>}
                {report.retrieval?.applied_feedback?.length > 0 && <details>
                  <summary>Relevance feedback used ({report.retrieval.applied_feedback.length})</summary>
                  {report.retrieval.applied_feedback.map(review => <p key={review.review_id}>
                    Source {review.source_id} · {review.relevant ? 'useful' : 'not relevant'} · reviewed {review.reviewed_at}
                  </p>)}
                </details>}
                {report.collection && <section aria-label="Source collection"><h3>Source collection</h3>
                  <p>Status: {report.collection.status.replaceAll('_', ' ')} · {report.collection.metadata_records} metadata records · {report.collection.fulltext_stored} full texts stored</p>
                  {report.collection.crossref && <p>Crossref abstracts · {report.collection.crossref.status.replaceAll('_', ' ')} · {report.collection.abstracts_stored} stored</p>}
                  {report.collection.archive_resolution && <div>
                    <p>Full-text identifier lookup · {report.collection.archive_resolution.doi} · {report.collection.archive_resolution.pmcid || report.collection.archive_resolution.status.replaceAll('_', ' ')}</p>
                    {report.collection.archive_resolution.attempts?.map((attempt, i) => <p key={i}>{attempt.provider}: {attempt.reason.replaceAll('_', ' ')}</p>)}
                  </div>}
                  <p>{report.collection.scope}</p>
                  {report.collection.bounded && <p className="warning">The collection limit was reached. This search is incomplete.</p>}
                  {report.collection.errors.map((item,i)=><div className="warning" key={i}>
                    <p>{item.stage}{item.pmcid && ' · ' + item.pmcid}: {item.message}</p>
                    {item.attempts?.map((attempt,j)=><p key={j}>{attempt.provider}: {attempt.reason.replaceAll('_', ' ')}</p>)}
                  </div>)}
                  {report.collection.fallbacks?.map((item,i)=><div key={i}>
                    <p>{item.pmcid} collected using a fallback provider.</p>
                    {item.attempts.map((attempt,j)=><p key={j}>{attempt.provider}: {attempt.reason.replaceAll('_', ' ')}</p>)}
                  </div>)}
                  {report.collection.identity_unverified?.map((item,i)=><p className="warning" key={i}>
                    {item.pmcid}: article XML did not report a PMC identifier; identity needs review.
                  </p>)}
                  {report.collection.adaptation && <p>Follow-up: {report.collection.adaptation.decision.replaceAll('_', ' ')} · Candidate study identifiers: {report.collection.adaptation.before.candidate_study_ids} before, {report.collection.adaptation.after.candidate_study_ids} after</p>}
                  {report.collection.adaptation?.review_required && <p className="warning">Reviewer records disagree on study context. Resolve the review conflict before interpreting it.</p>}
                  <details><summary>Search strategy and queries</summary>{report.collection.queries.map((item,i)=><div key={i}><p>{item.strategy}: {item.query}</p>{item.reason && <p>{item.reason}</p>}{item.provider && <p>Metadata provider: {item.provider}</p>}{item.fallback_used && <p>Europe PMC was unavailable or returned an invalid response; the fallback was used.</p>}</div>)}</details>
                </section>}
                {report.findings?.length > 0 && <section><h3>Extracted candidate findings</h3><p>Exact source statements. Scientific meaning and study context still require review.</p>{report.findings.map((f,i)=><article className="citation" key={i}><span>{f.citation} · {f.method}</span><blockquote>{f.statement}</blockquote><p>Measurements found: {f.measurements.join(', ')||'none'}</p><ReportedExposure values={f.reported_exposure}/></article>)}</section>}
                {report.supplemental_finding && <section aria-label="Additional candidate for verification">
                  <h3>Additional candidate for verification</h3>
                  <p>Recovered from the same source. This does not replace a finding or change the assessment.</p>
                  <article className="citation">
                    <a href={'#passage-'+report.supplemental_finding.citation}>[{report.supplemental_finding.citation}]</a>
                    <blockquote>{report.supplemental_finding.statement}</blockquote>
                  </article>
                </section>}
                {report.review_candidates?.length > 0 && <section aria-label="Other source quotes to check">
                  <h3>Other source quotes to check</h3>
                  <p>These quotes are for review. They don’t replace findings or change the assessment.</p>
                  {report.review_candidates.map(quote => <article className="citation" key={quote.citation + ':' + quote.start_offset}>
                    <a href={'#passage-'+quote.citation}>[{quote.citation}]</a>
                    <blockquote>{quote.statement}</blockquote>
                  </article>)}
                </section>}
                {report.evidence_next_steps?.length > 0 && <section aria-label="Evidence gaps and next actions">
                  <h3>Evidence gaps and next actions</h3>
                  <ol>{report.evidence_next_steps.map((step,i)=><li key={step.code+i}>
                    <strong>{step.observed}</strong>
                    {step.citations.map(label=><span key={label}> <a href={'#passage-'+label}>[{label}]</a></span>)}
                    <p>{step.action}</p>{step.target && <p>Look for: {step.target}.</p>}
                  </li>)}</ol>
                </section>}
                <DomainChecks specialist={report.domain_specialist} critic={report.domain_provenance_critic}/>
                {report.critique && <details><summary>Evidence critic decision</summary><p>{report.critique.reason}</p>{report.critique.missing_checks.map(x=><p key={x}>{x}</p>)}{report.critique.potential_disagreements.map((pair,i)=><DisagreementReview key={i} pair={pair}/>)}{report.critique.comparison_notes?.map((note,i)=><p key={'context'+i}>[{note.left}] / [{note.right}] · {note.reason.replaceAll('_',' ')}</p>)}{report.critique.rejected_proposals?.map((r,i)=><p key={'rejected'+i}>Rejected model proposal: {r.check.reasons.join('; ')}</p>)}</details>}
                {report.hypotheses?.map((h,i)=><article className="citation" key={'h'+i}><h3>Follow-up proposal · requires review</h3><p>{h.statement}</p>{h.evidence_id && <small>Model-selected sentence {h.evidence_id} · characters {h.start_offset}–{h.end_offset}</small>}{!h.evidence_refs?.length && <blockquote>{h.basis_quote}</blockquote>}<p>{h.mechanism}</p><p>Falsification: {h.falsification}</p><ExperimentPlan plan={h.experiment_plan} evidence={h.evidence_refs}/><PriorArt screen={h.prior_art}/>{h.kind !== 'exposure_comparison_candidate' && <ProposalReview check={h.consistency_check}/>}<p>No experiment has been executed. Novelty has not been established.</p></article>)}
                {report.source_manifest?.length > 0 && <section aria-label="Original evidence sources">
                  <h3>Original evidence sources</h3>
                  <p>Open the source record or download the archived original when available. A source file does not establish a scientific verdict.</p>
                  {report.source_manifest.map(item=><article className="citation" key={item.source_id}>
                    <h4>{item.title}</h4>
                    {safeLink(item.url) && <p><a href={safeLink(item.url)} target="_blank" rel="noreferrer">Open source record</a></p>}
                    <p>License as recorded: {item.license_as_recorded}</p>
                    <p>Passages: {item.citations.map(label=><span key={label}> <a href={'#passage-'+label}>[{label}]</a></span>)}</p>
                    {item.review_changed && <p className="warning">Source review changed since this report. Check its status before relying on it.</p>}
                    {item.original ? <><button className="quiet" onClick={()=>downloadFile('/runs/'+run.id+'/sources/'+encodeURIComponent(item.source_id)+'/original','ares-source.'+item.original.format)}>Download archived {item.original.format.toUpperCase()}</button>
                      <details><summary>Archive integrity</summary><code>SHA-256 {item.original.sha256}</code></details></> : <p>No archived original download verified.</p>}
                  </article>)}
                </section>}
                {report.citations.map(citation => <article className="citation" key={citation.label} id={'passage-' + citation.label} tabIndex={-1}>
                  <div className="citation-heading"><span className="citation-label">{citation.label}</span><span>{citation.origin.endsWith('_metadata') ? 'Bibliographic metadata' : citation.origin.endsWith('_fulltext') ? 'Licensed full-text passage' : citation.origin === 'crossref_abstract' ? 'Licensed publisher abstract via Crossref' : 'Source passage'}</span></div>
                  <h4>{citation.title}</h4>{citation.pdf_pages?.length > 0 && <p>PDF pages {citation.pdf_pages.map(item => item.page + (item.method === 'ocr' ? ' (OCR)' : '')).join(', ')}</p>}<blockquote>{citation.quote}</blockquote>
                  <SourceTrace trace={citation.source_trace}/><DataLocations locations={citation.data_locations}/><div className="citation-meta"><a href={safeLink(citation.url)} target="_blank" rel="noreferrer">{citation.url}</a><span>Characters {citation.start_offset}–{citation.end_offset}</span></div>
                  {project.role === 'owner' && <div><button className="quiet" onClick={async()=>{try{await api('/projects/'+project.id+'/runs/'+run.id+'/feedback',{method:'POST',body:JSON.stringify({source_id:citation.source_id,relevant:true})});setError('Relevance feedback saved for future similar queries.')}catch(e){setError(e.message)}}}>Useful source</button><button className="quiet" onClick={async()=>{try{await api('/projects/'+project.id+'/runs/'+run.id+'/feedback',{method:'POST',body:JSON.stringify({source_id:citation.source_id,relevant:false})});setError('Relevance feedback saved for future similar queries.')}catch(e){setError(e.message)}}}>Not relevant</button></div>}
                  <details><summary>Provenance</summary><p>{citation.license_status}</p>{citation.attribution?.length > 0 && <p>{citation.attribution.join(', ')}</p>}<code>SHA-256 {citation.digest}</code><p>Stored {new Date(citation.retrieved_at).toLocaleString()}</p></details>
                </article>)}
                <div className="limitations"><h4>Assessment limits</h4>{report.limitations.map(item => <p key={item}>{item}</p>)}</div>
              </> : running && preview?.stage === 'evidence_ready' ? <section className="passage-preview" aria-label="Preliminary evidence">
                <h3>Checked passages</h3>
                <p>{preview.payload.passages} passages from {preview.payload.sources} sources. The final assessment is pending.</p>
                {preview.payload.findings.map(f => <article className="citation" key={f.source_id + ':' + f.start_offset}>
                  <h4>[{f.citation}] {f.title}</h4><blockquote>{f.quote}</blockquote>
                  <small>Characters {f.start_offset}–{f.end_offset}</small>
                </article>)}
                {!preview.payload.findings.length && <p>The extractor found no candidate observations.</p>}
              </section> : <div className="empty-report"><span>⌕</span><h3>{running ? 'Following the research workflow' : 'A clear path back to every source'}</h3><p>{running ? 'Progress appears as the backend finishes each step.' : 'Add source text and start a question to build an evidence report with exact citations.'}</p></div>}
            </section>
            <section className="activity-panel"><div className="section-heading"><h2>Activity</h2>{running && <button className="quiet" onClick={async () => { try { await api('/projects/' + project.id + '/runs/' + run.id + '/cancel', { method: 'POST' }); } catch (exc) { setError(exc.message); } }}>Cancel</button>}</div>
              {events.length ? <ol className="timeline">{events.map(event => <li key={event.id}><span className={'event-icon ' + (event.stage.includes('failed') ? 'failed' : '')}/><div><strong>{STAGES[event.stage] || event.stage}</strong><p>{event.payload.message || (event.payload.count !== undefined ? event.payload.count + ' records received' : event.payload.exact_spans_checked !== undefined ? event.payload.exact_spans_checked + ' exact spans checked' : event.payload.passages !== undefined ? event.payload.passages + ' matching passages' : event.stage === 'report' ? 'Report persisted with citations' : '')}</p><time>{new Date(event.created_at).toLocaleTimeString()}</time></div></li>)}</ol> : <p className="muted">Run activity will appear here.</p>}
            </section>
          </div>
        </> : tab === 'memory' && project ? <Memory key={project.id} api={api} project={project}/> : tab === 'evidence' && project ? <Evidence key={project.id} api={api} project={project} sources={sources} onResearchClaim={claim=>{setSelectedClaim(claim);setQuestion(claim.statement);setTab('research')}}/> : <section className="source-list">
          {!sources.length && <div className="empty-report"><h3>No sources yet</h3><p>Add text you have permission to use, with its source URL and license information.</p></div>}
          {sources.map(source => <article key={source.id}><div><span className="source-icon">▤</span></div><div className="source-content"><h3>{source.title}</h3><a href={safeLink(source.url)} target="_blank" rel="noreferrer">{source.url}</a><p>{source.text.slice(0, 220)}{source.text.length > 220 ? '…' : ''}</p><span className={'source-status ' + source.status}>{source.status}</span><span className="source-kind">{source.origin.replaceAll('_', ' ')}</span>{source.origin === 'user_pdf' && source.status === 'active' && <button className="quiet" onClick={() => setModal({ type:'draft', source })}>Review draft claims</button>}{source.origin === 'user_pdf' && <button className="quiet" onClick={() => downloadFile('/sources/' + source.id + '/original.pdf', 'ares-source.pdf')}>Download original PDF</button>}{['user_pdf', 'europepmc_fulltext', 'ncbi_bioc_fulltext', 'ncbi_oai_fulltext', 'crossref_abstract'].includes(source.origin) && <button className="quiet" onClick={() => downloadFile('/sources/' + source.id + '/document', 'ares-source-document.json')}>Download structured source</button>}</div><button className="quiet" disabled={project?.role === 'viewer'} onClick={() => setModal({ type: 'review', source })}>Review</button></article>)}
        </section>}
        <footer>ARES <span>Evidence stays traceable. Conclusions stay open to review.</span></footer>
        <BuildInfo backend={user?.build_revision}/>
      </div>
    </main>
    {!user && <div className="overlay"><form className="modal login" role="dialog" aria-modal="true" aria-labelledby="login-heading" onSubmit={login}><div className="brand-mark">A</div><p className="eyebrow">PRIVATE RESEARCH WORKSPACE</p><h2 id="login-heading">Welcome to ARES.</h2><p>Use the access token configured in your hosted environment.</p><label htmlFor="token">Access token</label><input id="token" type="password" autoComplete="off" value={entry} onChange={event => setEntry(event.target.value)} required minLength={32}/><button className="primary" disabled={busy}>Open workspace ↗</button>{error && <p className="error" role="alert">{error}</p>}</form></div>}
    {user && modal && <div className="overlay" onClick={event => { if (event.target === event.currentTarget) setModal(null); }}><div className="modal" role="dialog" aria-modal="true" aria-label={modal.type}><button className="close" aria-label="Close dialog" onClick={() => setModal(null)}>×</button>
      {error && <p role="alert" className="error">{error}</p>}
      {modal.type === 'projects' && <><h2>Projects</h2><div className="project-options">{projects.map(item => <button key={item.id} onClick={() => { setProject(item); setModal(null); }}>{item.name}<small>{item.role}</small></button>)}</div><form onSubmit={createProject}><label htmlFor="project-name">New project</label><input id="project-name" name="name" placeholder="Materials research" required maxLength={200}/><button className="primary" disabled={busy}>Create project</button></form></>}
      {modal.type === 'pdf' && <form onSubmit={uploadPdf}><h2>Upload research PDF</h2><p>Up to 10 MB and 40 pages. English OCR runs on up to eight pages without a text layer.</p><label>PDF file<input name="file" type="file" accept=".pdf,application/pdf" required/></label><label>Title<input name="title" maxLength={500}/></label><label>Study identifier<input name="study_id" maxLength={500} placeholder="DOI or study ID, if known"/></label><label>License or permission<input name="license_status" required maxLength={200}/></label><button className="primary" disabled={busy}>Upload PDF</button></form>}
      {modal.type === 'source' && <form onSubmit={addSource}><h2>Add a source</h2><button type="button" className="secondary" onClick={() => setModal({type:'pdf'})}>Upload a PDF</button><p>Paste text you have permission to store. The original text is preserved for exact citations.</p><label>Title<input name="title" maxLength={500} placeholder="Study title"/></label><label>Source URL or reference<input name="url" required maxLength={2000} placeholder="https://…"/></label><label>License or permission<input name="license_status" required maxLength={200} placeholder="CC BY 4.0, or your permission to use this text"/></label><label>Study identifier<input name="study_id" maxLength={500} placeholder="DOI or trial ID, if known"/></label><label>Source text<textarea name="text" required maxLength={100000} rows={7}/></label><button className="primary" disabled={busy}>Save source</button></form>}
      {modal.type === 'review' && <form onSubmit={review}><h2>Review source</h2><p>{modal.source.title}</p><label>Status<select name="status" defaultValue={modal.source.status}><option>active</option><option>retracted</option><option>excluded</option></select></label><label>Reason and supporting reference<textarea name="reason" required minLength={8} maxLength={2000} rows={4}/></label><button className="primary" disabled={busy}>Record review</button></form>}
      {modal.type === 'draft' && <DraftReview key={project.id+modal.source.id} api={api} project={project} source={modal.source} sources={sources} onDownload={downloadFile}
        onClaim={claim=>{setSelectedClaim(claim);setQuestion(claim.statement);setTab('research');setModal(null)}}/>}
      {modal.type === 'tool' && <Calculations key={project.id} api={api} project={project}/>}
    </div></div>}
  </div>;
}
const root = document.getElementById('root');
if (root) createRoot(root).render(<App/>);
