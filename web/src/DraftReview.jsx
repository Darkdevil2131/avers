import DataLocations from './DataLocations';
import React, {useEffect, useRef, useState} from 'react';
import {fields as contextFields} from './Evidence.jsx';

const ACTIVE = new Set(['queued', 'running']);
const REFRESH_MS = 5000;
const WATCH_MS = 120000;

function citationUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

export default function DraftReview({api, project, source, onClaim, onDownload}) {
  const [page,setPage]=useState(''),[draft,setDraft]=useState(null);
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [selected,setSelected]=useState([]),[external,setExternal]=useState(false),[packet,setPacket]=useState(null);
  const [recovered,setRecovered]=useState([]);
  const [quantitative,setQuantitative]=useState(false);
  const [triage,setTriage]=useState({});
  const spanKey = candidate => candidate.start_offset + ":" + candidate.end_offset;
  const editsFor = candidate => triage[spanKey(candidate)] || {};
  const updateTriage = (candidate, update) => setTriage(old => ({
    ...old, [spanKey(candidate)]: {...old[spanKey(candidate)], ...update},
  }));
  const selectionBody = candidate => {
    const {statement, fingerprint} = editsFor(candidate);
    return {page:candidate.page,start_offset:candidate.start_offset,end_offset:candidate.end_offset,
      source_digest:draft.source_digest,statement,fingerprint,
      ...(candidate.recovered ? {recovered:true} : {})};
  };
  const validClaim = candidate => (editsFor(candidate).statement ?? candidate.quote).trim().length >= 8;
  const apiRef = useRef(api);
  useEffect(() => { apiRef.current = api; }, [api]);
  const [watchUntil, setWatchUntil] = useState(0);
  const [refreshNotice, setRefreshNotice] = useState('');
  const [followUps, setFollowUps] = useState({});
  const [edits, setEdits] = useState({});
  const changes = (packet?.items || []).flatMap(item =>
    item.revision_candidates?.some(candidate => candidate.id === edits[item.claim_id])
      ? [{claim_id: item.claim_id, candidate_id: edits[item.claim_id]}] : []);
  async function downloadRevision() {
    setBusy(true);
    setError('');
    try {
      const follow_ups = Object.fromEntries(packet.items
        .filter(item => item.report?.assessment === 'inconclusive')
        .map(item => [item.claim_id, followUps[item.claim_id]?.trim() || ''])
        .filter(([,value]) => value.length >= 8));
      await onDownload('/sources/'+source.id+'/draft-revision.pdf','ares-proposed-draft.pdf',
        {source_digest: packet.source_digest, changes, ...(Object.keys(follow_ups).length ? {follow_ups} : {})});
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const pageText = useRef(null);
  const visibleCandidates = draft ? [
    ...recovered.filter(item => !page || String(item.page) === page),
    ...draft.candidates.filter(item => !recovered.some(entry => spanKey(entry) === spanKey(item))),
  ] : [];
  function recoverSelection() {
    const input = pageText.current;
    const snapshot = draft.page_snapshot;
    const quote = snapshot.text.slice(input.selectionStart, input.selectionEnd);
    const start = snapshot.start + Array.from(snapshot.text.slice(0, input.selectionStart)).length;
    const end = start + Array.from(quote).length;
    if (Array.from(quote.trim()).length < 8 || end - start > 600) {
      setError('Select between 8 and 600 characters on this page.');
      return;
    }
    setError('');
    if (!recovered.some(item => item.start_offset === start && item.end_offset === end)) {
      setRecovered(old => [...old, {quote, page:snapshot.page, method:snapshot.method,
        start_offset:start, end_offset:end, suggested_claim:true, recovered:true}]);
    }
  }
  const pending = packet?.items.some(item => ACTIVE.has(item.status));
  const path='/projects/'+project.id+'/sources/'+source.id;
  useEffect(()=>{
    let live=true;
    setError('');
    setDraft(null);
    const query = new URLSearchParams();
    if (page) query.set('page', page);
    if (quantitative) query.set('quantitative', 'true');
    api(path+'/draft-excerpts'+(query.size?'?'+query.toString():'')).then(data=>{
      if(live)setDraft(data);
    }).catch(e=>{if(live)setError(e.message)});
    return ()=>{live=false};
  },[path,page,quantitative]);
  useEffect(() => {
    if (!pending || busy || !watchUntil || refreshNotice) return;
    if (Date.now() >= watchUntil) {
      setRefreshNotice('Automatic refresh paused. Refresh to check for further progress.');
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const next = await apiRef.current(path+'/draft-packet', {signal: controller.signal});
        if (!controller.signal.aborted) setPacket(next);
      } catch {
        if (!controller.signal.aborted) {
          setRefreshNotice('Could not refresh. The review runs can continue; refresh to check their status.');
        }
      }
    }, Math.min(REFRESH_MS, watchUntil - Date.now()));
    return () => { clearTimeout(timer); controller.abort(); };
  }, [path, packet, pending, busy, watchUntil, refreshNotice]);

  async function select(candidate) {
    setBusy(true);setError('');
    try {
      const claim=await api(path+'/draft-claims',{method:'POST',body:JSON.stringify(selectionBody(candidate))});
      onClaim(claim);
    } catch(e){setError(e.message)}
    finally{setBusy(false)}
  }
  const selectedExcerpt = c => selected.some(s=>spanKey(s)===spanKey(c));
  function toggle(c) {
    setSelected(old=>old.some(s=>spanKey(s)===spanKey(c))
      ? old.filter(s=>spanKey(s)!==spanKey(c))
      : old.length<8?[...old,c]:old);
  }
  async function viewPacket() {
    setPacket(await api(path+'/draft-packet'));
    setRefreshNotice('');
    setWatchUntil(Date.now() + WATCH_MS);
  }
  async function loadPacket() {
    setBusy(true);setError('');
    try { await viewPacket(); } catch(e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function queueBatch() {
    setBusy(true);setError('');
    try {
      await api(path+'/draft-batch',{method:'POST',body:JSON.stringify({
        excerpts:selected.map(selectionBody),external,
      })});
      setSelected([]);
      await viewPacket();
    } catch(e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <section aria-label="Draft claim review">
    <h2>Review a draft claim</h2>
    <p>{source.title}</p>
    <p>Choose exact excerpts to research individually or together. This draft is not independent evidence for its own claim.</p>
    {error&&<p className="error" role="alert">{error}</p>}
    <button type="button" className="secondary" disabled={busy} onClick={loadPacket}>View or refresh combined review</button>
    {packet&&<section aria-label="Combined draft review">
      <h3>Combined draft review</h3>
      <p role="status">{packet.items.filter(item => item.status === 'completed').length} of {packet.items.length} reviews complete.
        {refreshNotice ? ' '+refreshNotice : pending ? ' Checking for updates.' : ''}</p>
      {packet.truncated&&<p>Showing the latest 40 selected claims.</p>}
      {packet.coverage&&<details>
        <summary>Draft passage coverage by page</summary>
        <p>{packet.coverage.scope}</p>
        {packet.coverage.packet_truncated&&<p>Review counts only include the latest 40 saved claims shown here.</p>}
        <ul>{packet.coverage.pages.map(row=><li key={row.page}>
          <strong>Page {row.page}: </strong>
          {row.extraction === null ? 'No extracted text. Inspect the original.' :
            `${row.offered} offered${row.offer_capped ? ' (passage limit reached)' : ''}; ${row.selected} selected; ${row.completed} completed; ${row.current} without known stale evidence.`}
          {row.selected_outside_offered > 0 &&
            <p>{row.selected_outside_offered} selected outside offered passages; {row.completed_outside_offered} completed.</p>}
          {row.extraction !== null && row.offered > row.selected &&
            <button type="button" onClick={()=>setPage(String(row.page))} disabled={busy}>
              Show page {row.page} excerpts
            </button>}
        </li>)}</ul>
      </details>}
      {!packet.items.length&&<p>No claims have been saved yet.</p>}
      <ol>{packet.items.map(item=><li key={item.claim_id}><strong>{item.status.replaceAll('_',' ')} · Page {item.location.page||'unknown'}</strong>
        <p>{item.statement}</p>
        {item.draft_quote && item.draft_quote !== item.statement && <blockquote>{item.draft_quote}</blockquote>}
        {item.report&&<><p>Assessment: {item.report.assessment}</p><p>{item.report.summary}</p>
          {(item.report.outdated_sources?.length > 0 || item.report.review_links_changed) ?
            <p>Evidence or review records changed. Rerun this claim before relying on the assessment.</p> : null}
          {item.report.reviewed_evidence && <details>
            <summary>Reviewed evidence relationships</summary>
            <p>{item.report.reviewed_evidence.scope}</p>
            {item.report.reviewed_evidence.snapshot_truncated &&
              <p>The saved evidence snapshot was capped; counts reflect only its included links.</p>}
            {[['supports','Supporting evidence'], ['contradicts','Opposing evidence']].map(([stance,label]) => {
              const group = item.report.reviewed_evidence.groups[stance];
              return <section key={stance} aria-label={label}>
                <strong>{label}: {group.count} reviewed links (showing {group.items.length})</strong>
                {group.items.length > 0 && <ul>{group.items.map((row, index) => {
                  const url = citationUrl(row.url);
                  return <li key={index}>
                    {url ? <a href={url} target="_blank" rel="noreferrer">{row.title}</a> : row.title}
                    {' · Extracted characters '+row.start_offset+'–'+row.end_offset}
                    <p>Source text SHA-256: {row.digest}</p>
                  </li>;
                })}</ul>}
              </section>;
            })}
          </details>}
          {item.report.citations?.length > 0 && <ul aria-label="Citations">
            {item.report.citations.map(c => {
              const url = citationUrl(c.url);
              const decision = item.report.space_observation_review?.find(check => check.citation === c.label);
              return <li key={c.label}>[{c.label}] {url ?
                <a href={url} target="_blank" rel="noreferrer">{c.title}</a> : c.title}
                {' · Characters '+c.start_offset+'–'+c.end_offset}
                {c.license_status && <p>{c.license_status}</p>}
                {c.quote && <blockquote>{c.quote}</blockquote>}
                <DataLocations locations={c.data_locations}/>
                {c.space_observation && <p>Observation context · {Object.entries(c.space_observation)
                  .map(([field,state])=>field+' '+state).join(' · ')}</p>}
                {decision && <p>Critic · {decision.reason}
                  {decision.reused_study && ' Other passages reuse the same study.'}</p>}
                {decision?.observation_independence_note && <p>{decision.observation_independence_note}</p>}
                {c.draft_context && !c.space_observation && <p>Literal context check · {Object.entries(c.draft_context)
                  .map(([field,state])=>field.replaceAll('_',' ')+' '+state).join(' · ')}</p>}</li>;
            })}
          </ul>}
          {item.report.shared_observation_pointers?.length > 0 && <ul aria-label="Shared publisher data pointers">
            {item.report.shared_observation_pointers.map(shared => <li key={shared.programme+':'+shared.observation}>
              <strong>Shared publisher pointer</strong>
              {' · '+shared.citations.map(label=>'['+label+']').join(' ')}
              {' · JWST programme '+shared.programme+', observation '+shared.observation}
              <p>{shared.note}</p>
            </li>)}
          </ul>}
          {item.report.evidence_next_steps?.length > 0 && <ul aria-label="Next steps">
            {item.report.evidence_next_steps.map((step, index) => <li key={index}>
              <p>{step.observed} {step.citations.map(label => '['+label+']').join(' ')}</p>
              <p>Next: {step.action}</p>
            </li>)}
          </ul>}
        </>}
        {project.role !== 'viewer' && item.report?.assessment === 'inconclusive' &&
          <label>Researcher follow-up for PDF
            <textarea maxLength={600} value={followUps[item.claim_id] || ''} disabled={busy}
              onChange={e=>setFollowUps(old=>({...old,[item.claim_id]:e.target.value}))}/>
          </label>}
        {project.role !== 'viewer' && item.revision_candidates?.length > 0 &&
          <fieldset disabled={busy}>
            <legend>Proposed replacement wording (requires your review)</legend>
            <label><input type="radio" name={'revision-'+item.claim_id} checked={!edits[item.claim_id]}
              onChange={() => setEdits(old => ({...old, [item.claim_id]: ''}))}/> Keep original</label>
            {item.revision_candidates.map(candidate => <label key={candidate.id}>
              <input type="radio" name={'revision-'+item.claim_id}
                checked={edits[item.claim_id] === candidate.id}
                disabled={changes.length >= 8 && !changes.some(edit => edit.claim_id === item.claim_id)}
                onChange={() => setEdits(old => ({...old, [item.claim_id]: candidate.id}))}/>
              {candidate.quote} ({candidate.title})
            </label>)}
          </fieldset>}
      </li>)}</ol>
      {packet.items.length>0&&onDownload&&<button type="button" className="secondary"
        onClick={()=>onDownload('/sources/'+source.id+'/draft-packet.pdf','ares-draft-review.pdf')}>Download combined review PDF</button>}
      {project.role !== 'viewer' && onDownload && changes.length > 0 &&
        <button type="button" className="secondary" disabled={busy} onClick={downloadRevision}>
          Download proposed revised PDF ({changes.length})
        </button>}
    </section>}
    <label><input type="checkbox" checked={quantitative} disabled={busy}
      onChange={e=>setQuantitative(e.target.checked)}/> Include quantitative comparisons and measurements (experimental)</label>
    {draft?<><label>PDF page<select value={page} onChange={e=>setPage(e.target.value)} disabled={busy}>
      <option value="">All pages</option>
      {draft.pages.map(n=><option key={n} value={n}>Page {n}</option>)}
    </select></label>
    {draft.truncated&&<p>Showing the first 100 excerpts. Choose a page to narrow the view.</p>}
    {draft.blank_pages?.length > 0 && <p>No readable text on pages {draft.blank_pages.join(', ')}. Inspect the original.</p>}
    <p>Suggestions flag observation wording. Inspect unflagged passages, figures and tables in the original.</p>
    {draft.page_snapshot && project.role !== 'viewer' && <details>
      <summary>Recover a claim from page text</summary>
      <p>Highlight the original words, then add the passage for review. OCR text needs checking against the upload.</p>
      <label>Original extracted page text<textarea readOnly ref={pageText} value={draft.page_snapshot.text} rows={8}/></label>
      <button type="button" onClick={recoverSelection} disabled={busy}>Add highlighted passage</button>
    </details>}
    {!visibleCandidates.length&&<p>No selectable excerpts on this view.</p>}
    {project.role!=='viewer'&&<div>
      <p>{selected.length} of 8 excerpts selected for this batch.</p>
      <label><input type="checkbox" checked={external} disabled={busy}
        onChange={e=>setExternal(e.target.checked)}/> Search public literature sources using the selected claim text</label>
      <button type="button" className="primary" disabled={busy||!selected.length||selected.some(c=>!validClaim(c))} onClick={queueBatch}>Queue selected claims</button>
    </div>}
    <ol>{visibleCandidates.map(c=><li key={spanKey(c)} className="citation">
      <p>Page {c.page}{c.method==='ocr'?' · OCR, confirm against original':''}</p>
      <blockquote>{c.quote}</blockquote>
      {c.suggested_claim && <p>{c.recovered ? 'Recovered claim' : c.suggestion_reason === 'compact_measurement' ? 'Suggested measurement'
        : c.suggestion_reason === 'quantitative_comparison'
        ? 'Suggested quantitative comparison' : 'Suggested claim'} · Characters {c.start_offset}–{c.end_offset}</p>}
      {project.role !== 'viewer' && c.suggested_claim && <button type="button" disabled={busy}
        onClick={()=>{
          if (!editsFor(c).skipped) setSelected(old=>old.filter(item=>spanKey(item)!==spanKey(c)));
          updateTriage(c, {skipped: !editsFor(c).skipped});
        }}>{editsFor(c).skipped ? 'Restore suggestion' : 'Skip suggestion'}</button>}
      {project.role !== 'viewer' && c.suggested_claim && !editsFor(c).skipped && <details>
        <summary>Edit claim or add context</summary>
        <label>Claim wording<textarea maxLength={600} value={editsFor(c).statement ?? c.quote}
          onChange={e=>updateTriage(c,{statement:e.target.value})}/></label>
        {contextFields.map(field=><label key={field}>{field.replaceAll('_',' ')}
          <input maxLength={100} value={editsFor(c).fingerprint?.[field] ?? ''}
            onChange={e=>updateTriage(c,{fingerprint:{...editsFor(c).fingerprint,[field]:e.target.value}})}/>
        </label>)}
      </details>}
      {project.role!=='viewer'&&!editsFor(c).skipped&&<label><input type="checkbox" checked={selectedExcerpt(c)}
        disabled={busy||(!selectedExcerpt(c)&&selected.length>=8)}
        onChange={()=>toggle({...c,source_digest:draft.source_digest})}/> Add excerpt to batch</label>}
      {project.role!=='viewer'&&!editsFor(c).skipped&&<button type="button" className="secondary" disabled={busy||!validClaim(c)}
        onClick={()=>select(c)}>Research this excerpt</button>}
    </li>)}</ol></>:!error&&<p>Loading exact draft excerpts…</p>}
  </section>;
}
