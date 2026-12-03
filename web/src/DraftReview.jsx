import React, {useEffect, useState} from 'react';

export default function DraftReview({api, project, source, onClaim, onDownload}) {
  const [page,setPage]=useState(''),[draft,setDraft]=useState(null);
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [selected,setSelected]=useState([]),[external,setExternal]=useState(false),[packet,setPacket]=useState(null);
  const path='/projects/'+project.id+'/sources/'+source.id;
  useEffect(()=>{
    let live=true;
    setError('');
    setDraft(null);
    api(path+'/draft-excerpts'+(page?'?page='+page:'')).then(data=>{
      if(live)setDraft(data);
    }).catch(e=>{if(live)setError(e.message)});
    return ()=>{live=false};
  },[path,page]);
  async function select(candidate) {
    setBusy(true);setError('');
    try {
      const claim=await api(path+'/draft-claims',{method:'POST',body:JSON.stringify({
        page:candidate.page,start_offset:candidate.start_offset,end_offset:candidate.end_offset,
        source_digest:draft.source_digest,
      })});
      onClaim(claim);
    } catch(e){setError(e.message)}
    finally{setBusy(false)}
  }
  const selectedExcerpt = c => selected.some(s=>s.start_offset===c.start_offset);
  function toggle(c) {
    setSelected(old=>old.some(s=>s.start_offset===c.start_offset)
      ? old.filter(s=>s.start_offset!==c.start_offset)
      : old.length<8?[...old,c]:old);
  }
  async function viewPacket() {
    setPacket(await api(path+'/draft-packet'));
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
        excerpts:selected.map(c=>({page:c.page,start_offset:c.start_offset,end_offset:c.end_offset,
                                  source_digest:c.source_digest})),external,
      })});
      setSelected([]);
      await viewPacket();
    } catch(e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <section aria-label="Draft claim review">
    <h2>Review a draft claim</h2>
    <p>{source.title}</p>
    <p>Choose an exact excerpt to research. This draft is not independent evidence for its own claim.</p>
    {error&&<p className="error" role="alert">{error}</p>}
    <button type="button" className="secondary" disabled={busy} onClick={loadPacket}>View or refresh combined review</button>
    {packet&&<section aria-label="Combined draft review">
      <h3>Combined draft review</h3>
      {packet.truncated&&<p>Showing the latest 40 selected claims.</p>}
      {!packet.items.length&&<p>No claims have been saved yet.</p>}
      <ol>{packet.items.map(item=><li key={item.claim_id}><strong>{item.status.replaceAll('_',' ')} · Page {item.location.page||'unknown'}</strong>
        <p>{item.statement}</p>
        {item.report&&<><p>Assessment: {item.report.assessment}</p><p>{item.report.summary}</p></>}
      </li>)}</ol>
      {packet.items.length>0&&onDownload&&<button type="button" className="secondary"
        onClick={()=>onDownload('/sources/'+source.id+'/draft-packet.pdf','ares-draft-review.pdf')}>Download combined review PDF</button>}
    </section>}
    {draft?<><label>PDF page<select value={page} onChange={e=>setPage(e.target.value)} disabled={busy}>
      <option value="">All pages</option>
      {draft.pages.map(n=><option key={n} value={n}>Page {n}</option>)}
    </select></label>
    {draft.truncated&&<p>Showing the first 100 excerpts. Choose a page to narrow the view.</p>}
    {!draft.candidates.length&&<p>No selectable excerpts on this view.</p>}
    {project.role!=='viewer'&&<div>
      <p>{selected.length} of 8 excerpts selected for this batch.</p>
      <label><input type="checkbox" checked={external} disabled={busy}
        onChange={e=>setExternal(e.target.checked)}/> Search public literature sources using the selected claim text</label>
      <button type="button" className="primary" disabled={busy||!selected.length} onClick={queueBatch}>Queue selected claims</button>
    </div>}
    <ol>{draft.candidates.map(c=><li key={c.start_offset} className="citation">
      <p>Page {c.page}{c.method==='ocr'?' · OCR, confirm against original':''}</p>
      <blockquote>{c.quote}</blockquote>
      {project.role!=='viewer'&&<label><input type="checkbox" checked={selectedExcerpt(c)}
        disabled={busy||(!selectedExcerpt(c)&&selected.length>=8)}
        onChange={()=>toggle({...c,source_digest:draft.source_digest})}/> Add excerpt to batch</label>}
      {project.role!=='viewer'&&<button type="button" className="secondary" disabled={busy}
        onClick={()=>select(c)}>Research this excerpt</button>}
    </li>)}</ol></>:!error&&<p>Loading exact draft excerpts…</p>}
  </section>;
}
