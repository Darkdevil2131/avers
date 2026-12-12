import React from 'react';

export default function ReviewedClaim({claim, screen}) {
  return <section aria-label="Reviewed claim assessment">
    <h3>Reviewed claim</h3>
    <p><strong>{claim.statement}</strong></p>
    <p>{claim.reason}</p>
    <p>Based on recorded reviewer judgments. Study independence remains unverified.</p>
    {claim.study_dependency_audit?.truncated &&
      <p>Study-dependency review limit reached. The combined groups were not calculated.</p>}
    {claim.study_dependency_audit?.candidates.length > 0 &&
      <details>
        <summary>Shared study or archive identifiers ({claim.study_dependency_audit.candidates.length} linked groups)</summary>
        <p>Review these sources together. Different identifiers do not prove independence.</p>
        {claim.study_dependency_audit.candidates.flatMap(group => group.links).map(link =>
          <p key={link.kind + ':' + link.identifier}>{link.kind.replaceAll('_', ' ')} <code>{link.identifier}</code> · {link.evidence_ids.length} reviewed links</p>)}
      </details>}
    {screen && <section aria-label="Automated claim screening">
      <h4>Automated claim screening</h4>
      <p>Model suggestions for human review. Only recorded reviewer judgments affect the assessment.</p>
      <p>{screen.attempted} sentence pairs examined · {screen.status.replaceAll('_', ' ')}</p>
      {screen.status === 'population_review_required' &&
        <p>No automated direction: the claimed age group needs separate evidence and review.</p>}
      {screen.limited_overlap > 0 && <p>{screen.limited_overlap} sentences had too little overlap with the claim to screen.</p>}
      {screen.over_token_limit > 0 && <p>{screen.over_token_limit} pairs exceeded the model input limit.</p>}
      {screen.items.map(item => <article className="citation" key={item.citation + ':' + item.start_offset}>
        <h4>{item.signal.replaceAll('_', ' ')} · [{item.citation}]</h4>
        <blockquote>{item.statement}</blockquote>
        <p>Source characters {item.start_offset}–{item.end_offset}</p>
        {item.context && <details><summary>Source context</summary>
          <blockquote>{item.context.quote}</blockquote>
          <p>Characters {item.context.start_offset}–{item.context.end_offset}</p>
        </details>}
      </article>)}
      <details><summary>Screening model</summary><p>{screen.policy}</p><code>{screen.revision}</code></details>
    </section>}
    {claim.evidence.map(item => <article className="citation" key={item.id}>
      <h4>{item.title}</h4>
      <p>{item.stance} · {item.exclusions.length
        ? 'Excluded: ' + item.exclusions.map(reason => reason.replaceAll('-', ' ')).join(', ')
        : 'Included in assessment'}</p>
      {item.quote && <blockquote>{item.quote}</blockquote>}
      {item.quote_truncated && <p>Showing the first 2,000 characters of the linked span.</p>}
      <p>{item.rationale}</p>
      {item.context.fields.length > 0 && <p>Context fields: {item.context.fields.join(', ')}</p>}
      <details>
        <summary>Evidence provenance</summary>
        <p>{item.url}</p>
        <p>Characters {item.start_offset}–{item.end_offset}</p>
        <p>Study identifier {item.study_id}</p>
        <p>Review {item.id}</p>
        <code>SHA-256 {item.digest}</code>
      </details>
    </article>)}
  </section>;
}
