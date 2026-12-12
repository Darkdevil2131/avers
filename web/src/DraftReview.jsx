import DraftEvidenceCard from './DraftEvidenceCard';
import PdfTableReview from './PdfTableReview';
import React, {useEffect, useRef, useState} from 'react';
import {fields as contextFields} from './Evidence.jsx';

const ACTIVE = new Set(['queued', 'running']);
const REFRESH_MS = 5000;
const WATCH_MS = 120000;

export default function DraftReview({api, project, source, sources = [], onClaim, onDownload}) {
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
  const isTableReview = c => Boolean(c.table_review || c.table_review_required ||
    (draft?.page_snapshot?.page === c.page && draft.page_snapshot.table_review_regions?.some(
      region=>region.start_offset < c.end_offset && c.start_offset < region.end_offset)));
  const claimText = c => editsFor(c).statement ?? (isTableReview(c) ? '' : c.quote);
  const normalizeSpace = text => text.trim().replace(/\s+/g, ' ');
  const validClaim = c => claimText(c).trim().length >= 8 &&
    (!isTableReview(c) || normalizeSpace(claimText(c)) !== normalizeSpace(c.quote));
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
        start_offset:start, end_offset:end, suggested_claim:true, recovered:true,
        table_review_required: snapshot.table_review_regions?.some(
          region=>region.start_offset < end && start < region.end_offset) || false}]);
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
  const completePacket = draft && packet && !packet.truncated && packet.source_digest === draft.source_digest;
  const savedSpans = new Set(completePacket ? packet.items.map(item => spanKey(item.location)) : []);
  const stageable = completePacket ? (draft?.candidates || []).filter(c =>
    c.suggested_claim && !savedSpans.has(spanKey(c)) && !editsFor(c).skipped && validClaim(c)) : [];
  function stageSuggestions() {
    setSelected(old => [...old, ...stageable
      .filter(c => !old.some(prior => spanKey(prior) === spanKey(c)))
      .slice(0, 8-old.length).map(c=>({...c,source_digest:draft.source_digest,table_review_required:isTableReview(c)}))]);
  }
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
  async function retryReview(item) {
    setBusy(true);setError('');
    try {
      await api(path+'/draft-reviews/'+encodeURIComponent(item.run_id)+'/retry',{
        method:'POST',body:JSON.stringify({external:item.retry.external}),
      });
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
      {packet.coverage?.suggestions?.length > 0 && <details>
        <summary>Suggested passages to review by page</summary>
        <p>{packet.coverage.suggestions_scope}</p>
        <p>Mode: {quantitative ? 'quantitative' : 'standard'}.</p>
        <ul>{packet.coverage.suggestions.map(entry => {
          const row = entry[quantitative ? 'quantitative' : 'standard'];
          return <li key={entry.page}>
            <strong>Page {entry.page}: </strong>
            {row.suggested} flagged{row.offer_capped ? ' (passage limit reached)' : ''}; {row.selected} selected;
            {' '}{row.completed} completed; {row.current} without known stale evidence; {row.not_in_packet} not in this packet.
            {row.not_in_packet > 0 && <button type="button" onClick={()=>setPage(String(entry.page))} disabled={busy}>
              Review suggestions on page {entry.page}
            </button>}
          </li>;
        })}</ul>
      </details>}
      {!packet.items.length&&<p>No claims have been saved yet.</p>}
      <ol className="draft-claim-cards">{packet.items.map((item, index)=><li key={item.claim_id}>
        <DraftEvidenceCard item={item} ordinal={index + 1}/>
        {project.role !== 'viewer' && item.retry && <button type="button" className="secondary"
          disabled={busy} onClick={()=>retryReview(item)}>
          {item.retry.external ? 'Retry review with external sources' : 'Retry review'}
        </button>}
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
    <PdfTableReview api={api} project={project} draftId={source.id} sources={sources} onDownload={onDownload}/>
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
      {completePacket && <>
        <button type="button" className="secondary" onClick={stageSuggestions}
          disabled={busy || selected.length >= 8 || !stageable.some(c=>!selectedExcerpt(c))}>
          Stage visible unselected suggestions
        </button>
        <p>Staging only selects excerpts. Review them before queueing.</p>
      </>}
      <label><input type="checkbox" checked={external} disabled={busy}
        onChange={e=>setExternal(e.target.checked)}/> Search public literature sources using the selected claim text</label>
      <button type="button" className="primary" disabled={busy||!selected.length||selected.some(c=>!validClaim(c))} onClick={queueBatch}>Queue selected claims</button>
    </div>}
    <ol>{visibleCandidates.map(c=><li key={spanKey(c)} className="citation">
      <p>Page {c.page}{c.method==='ocr'?' · OCR, confirm against original':c.method==='unverified_text'?' · Layout unverified, check original':''}</p>
      {c.table_review && <p>{c.table_review.caption}<br/>
        {c.table_review.headings.length > 0 && <>{c.table_review.headings.join(' · ')}<br/></>}
        Check the original row, column and units. Enter the claim under “Edit claim or add context” before research.</p>}
      <blockquote>{c.quote}</blockquote>
      {isTableReview(c) && !c.table_review && <p>Check the original row, column and units. Enter the claim under “Edit claim or add context” before research.</p>}
      {(c.suggested_claim || isTableReview(c)) && <p>{isTableReview(c) ? 'Table for manual review' : c.recovered ? 'Recovered claim' : c.suggestion_reason === 'compact_measurement' ? 'Suggested measurement'
        : c.suggestion_reason === 'quantitative_comparison'
        ? 'Suggested quantitative comparison' : 'Suggested claim'} · Characters {c.start_offset}–{c.end_offset}</p>}
      {project.role !== 'viewer' && c.suggested_claim && <button type="button" disabled={busy}
        onClick={()=>{
          if (!editsFor(c).skipped) setSelected(old=>old.filter(item=>spanKey(item)!==spanKey(c)));
          updateTriage(c, {skipped: !editsFor(c).skipped});
        }}>{editsFor(c).skipped ? 'Restore suggestion' : 'Skip suggestion'}</button>}
      {project.role !== 'viewer' && (c.suggested_claim || isTableReview(c)) && !editsFor(c).skipped && <details>
        <summary>Edit claim or add context</summary>
        <label>Claim wording<textarea maxLength={600} value={claimText(c)}
          onChange={e=>updateTriage(c,{statement:e.target.value})}/></label>
        {contextFields.map(field=><label key={field}>{field.replaceAll('_',' ')}
          <input maxLength={100} value={editsFor(c).fingerprint?.[field] ?? ''}
            onChange={e=>updateTriage(c,{fingerprint:{...editsFor(c).fingerprint,[field]:e.target.value}})}/>
        </label>)}
      </details>}
      {project.role!=='viewer'&&!editsFor(c).skipped&&<label><input type="checkbox" checked={selectedExcerpt(c)}
        disabled={busy||(!selectedExcerpt(c)&&selected.length>=8)}
        onChange={()=>toggle({...c,source_digest:draft.source_digest,table_review_required:isTableReview(c)})}/> Add excerpt to batch</label>}
      {project.role!=='viewer'&&!editsFor(c).skipped&&<button type="button" className="secondary" disabled={busy||!validClaim(c)}
        onClick={()=>select(c)}>Research this excerpt</button>}
    </li>)}</ol></>:!error&&<p>Loading exact draft excerpts…</p>}
  </section>;
}
