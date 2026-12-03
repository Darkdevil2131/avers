import React, {useEffect, useState} from 'react';

export default function DraftReview({api, project, source, onClaim}) {
  const [page,setPage]=useState(''),[draft,setDraft]=useState(null);
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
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
  return <section aria-label="Draft claim review">
    <h2>Review a draft claim</h2>
    <p>{source.title}</p>
    <p>Choose an exact excerpt to research. This draft is not independent evidence for its own claim.</p>
    {error&&<p className="error" role="alert">{error}</p>}
    {draft?<><label>PDF page<select value={page} onChange={e=>setPage(e.target.value)} disabled={busy}>
      <option value="">All pages</option>
      {draft.pages.map(n=><option key={n} value={n}>Page {n}</option>)}
    </select></label>
    {draft.truncated&&<p>Showing the first 100 excerpts. Choose a page to narrow the view.</p>}
    {!draft.candidates.length&&<p>No selectable excerpts on this view.</p>}
    <ol>{draft.candidates.map(c=><li key={c.start_offset} className="citation">
      <p>Page {c.page}{c.method==='ocr'?' · OCR, confirm against original':''}</p>
      <blockquote>{c.quote}</blockquote>
      {project.role!=='viewer'&&<button type="button" className="secondary" disabled={busy}
        onClick={()=>select(c)}>Research this excerpt</button>}
    </li>)}</ol></>:!error&&<p>Loading exact draft excerpts…</p>}
  </section>;
}
